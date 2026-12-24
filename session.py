import multiprocessing as mp
from time import monotonic
from contextlib import nullcontext
from devices import get_microphone_options, device_snapshot, normalize_audio_name

# Same legacy Google service as the original app, with explicit TLS instead of HTTP.
GOOGLE_ENDPOINT = "https://www.google.com/speech-api/v2/recognize"


def select_device(options, name, index, duplicate=False, endpoint_id=None):
    items = list(options.values())
    def available(item):
        return item.get("available", True) and item.get("index") is not None

    if endpoint_id is not None:
        candidates = [i for i in items if i.get("endpoint_id") == endpoint_id]
        if len(candidates) == 1 and available(candidates[0]):
            return candidates[0]["index"]
        raise OSError("Selected capture endpoint unavailable")

    if name is None and index is None:
        if any(i.get("kind") == "default" and not i.get("available", True) for i in items):
            raise OSError("No active capture endpoint")
        return None
    if not name:
        raise OSError("Legacy microphone index needs reselection")

    name_key = normalize_audio_name(name)
    candidates = [i for i in items if i.get("name") and normalize_audio_name(i["name"]) == name_key]
    # Any saved Windows endpoint ID is authoritative above. Legacy same-name flags
    # mixed physical duplicates with host aliases; they cannot prove old identity.
    if any(i.get("endpoint_id") is not None for i in candidates):
        if len(candidates) == 1 and not duplicate and available(candidates[0]):
            candidate = candidates[0]
            if index is not None and index in candidate.get("legacy_indices", [candidate["index"]]):
                return candidate["index"]
        raise OSError("Legacy Windows microphone needs reselection")

    # Other platforms lack the Windows ID facility. Keep distinct routes, never map
    # an index-only value or an unmatched ambiguous friendly name.
    usable = [i for i in candidates if available(i)]
    at_index = [i for i in usable if i["index"] == index]
    if len(at_index) == 1:
        return index
    if len(usable) == 1 and not duplicate and not usable[0].get("duplicate", False):
        return usable[0]["index"]
    raise OSError("Selected microphone unavailable or ambiguous")


def capture(sr, index, language, cancel, pipe):
    if cancel.is_set():
        return
    engine = sr.Recognizer()
    engine.operation_timeout = 5
    with sr.Microphone(device_index=index) as source:
        engine.adjust_for_ambient_noise(source, duration=0.2)
        while not cancel.is_set():
            pipe.send(("status", "listening"))
            try:
                audio = engine.listen(source, timeout=1, phrase_time_limit=6)
                if cancel.is_set():
                    break
                pipe.send(("status", "processing"))
                while pipe.poll():
                    language = pipe.recv()
                if cancel.is_set():
                    break
                text = engine.recognize_google(audio, language=language, endpoint=GOOGLE_ENDPOINT)
                if text and not cancel.is_set():
                    pipe.send(("text", text))
            except (sr.WaitTimeoutError, sr.UnknownValueError):
                continue
            except (sr.RequestError, TimeoutError):
                pipe.send(("engine_error", "google_unavailable"))
                cancel.wait(0.5)


def worker(cancel, pipe, config, enumerate_devices):
    try:
        import speech_recognition as sr
        # The real PortAudio snapshot stays initialized through capture (also while
        # SpeechRecognition creates its own PyAudio object). A numeric index cannot
        # be reinterpreted by a fresh device enumeration between selection and open.
        inventory = (device_snapshot() if enumerate_devices is get_microphone_options
                     else nullcontext(enumerate_devices()))
        with inventory as options:
            pipe.send(("devices", options))
            if config is None or cancel.is_set():
                return
            endpoint_id = config[3] if len(config) == 5 else None
            try:
                index = select_device(options, *config[:3], endpoint_id)
            except OSError:
                pipe.send(("engine_error", "microphone_reselect"))
                return
            if not cancel.is_set():
                capture(sr, index, config[-1], cancel, pipe)
    except Exception:
        # Never leak transcript, endpoint, credentials or exception strings to diagnostics.
        pipe.send(("engine_error", "microphone_error"))
    finally:
        pipe.close()


class Session:
    def __init__(self, target=worker, clock=monotonic):
        self.target = target
        self.clock = clock
        self.process = self.pending = self.deadline = None
        self.closing = self.scanning = False

    def start(self, *args):
        if self.closing:
            return
        if self.process is not None:
            if self.deadline is not None:
                self.pending = args
            return
        # Keep the microphone worker and Tk state isolated on every OS.
        context = mp.get_context("spawn")
        self.cancel = context.Event()
        self.pipe, child = context.Pipe()
        process = context.Process(target=self.target, args=(self.cancel, child, *args), daemon=True)
        try:
            process.start()
        except Exception:
            self.pipe.close()
            raise
        finally:
            child.close()
        self.scanning = bool(args and args[0] is None)
        self.process = process
        self.timeout = 20
        self.last = self.clock()

    def stop(self, close=False):
        self.closing |= close
        self.pending = None
        if self.process is not None and self.deadline is None:
            self.cancel.set()
            self.deadline = self.clock() + 2

    def language(self, value):
        if self.process is not None and self.deadline is None:
            try:
                self.pipe.send(value)
            except OSError:
                pass

    def poll(self, apply):
        process = self.process
        if process is None:
            return
        if self.deadline is None:
            drained = False
            for _ in range(32):
                try:
                    if not self.pipe.poll():
                        break
                    message = self.pipe.recv()
                except (EOFError, OSError):
                    drained = True
                    break
                self.last = self.clock()
                apply(*message)
                if self.deadline is not None:
                    break
            if self.clock() - self.last > self.timeout:
                self.stop()
                apply("engine_error", "session_timeout")
        if process.is_alive():
            if self.deadline is not None and self.clock() >= self.deadline:
                process.terminate()
            return
        # Stay within the same 32-message budget even after worker exit.
        # A closed pipe also polls ready, so distinguish EOF from backlog.
        if self.deadline is None and not drained:
            return
        process.join()
        if process.exitcode and self.deadline is None:
            apply("engine_error", "session_crash")
        self.pipe.close()
        process.close()
        self.scanning = False
        self.process = self.deadline = None
        apply("status", "idle")
        if self.pending is not None:
            args, self.pending = self.pending, None
            self.start(*args)
