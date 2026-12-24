"""Read-only capture endpoint discovery for spawned/frozen workers.

Windows MMDevice IDs are the persisted identity. PortAudio's Python wrapper
does not expose endpoint IDs, so only independently unambiguous routes are used.
"""
import ctypes
from ctypes import wintypes
from collections import defaultdict
from contextlib import contextmanager
import sys
import uuid

WASAPI, DIRECTSOUND, MME = 13, 1, 2
PRIORITY = (WASAPI, DIRECTSOUND, MME)
ALIASES = {"microsoft sound mapper - input", "primary sound capture driver"}


def normalize_audio_name(name):
    return str(name).strip().casefold()


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]

    def __init__(self, value):
        guid = uuid.UUID(value)
        self.Data1 = guid.time_low
        self.Data2 = guid.time_mid
        self.Data3 = guid.time_hi_version
        self.Data4[:] = guid.bytes[8:]


class PROPERTYKEY(ctypes.Structure):
    _fields_ = [("fmtid", GUID), ("pid", wintypes.DWORD)]


class PROPVARIANT_VALUE(ctypes.Union):
    _fields_ = [
        ("pwszVal", wintypes.LPWSTR),
        # A counted pointer variant occupies 16 bytes on x64, not 8.
        ("raw", ctypes.c_ubyte * (2 * ctypes.sizeof(ctypes.c_void_p))),
    ]


class PROPVARIANT(ctypes.Structure):
    _anonymous_ = ("value",)
    _fields_ = [
        ("vt", wintypes.USHORT),
        ("wReserved1", wintypes.USHORT),
        ("wReserved2", wintypes.USHORT),
        ("wReserved3", wintypes.USHORT),
        ("value", PROPVARIANT_VALUE),
    ]


class WAVEINCAPS(ctypes.Structure):
    _fields_ = [
        ("wMid", wintypes.WORD), ("wPid", wintypes.WORD),
        ("vDriverVersion", wintypes.UINT), ("szPname", wintypes.WCHAR * 32),
        ("dwFormats", wintypes.DWORD), ("wChannels", wintypes.WORD),
        ("wReserved1", wintypes.WORD),
    ]


def com_method(pointer, index, result_type, *argument_types):
    vtable = ctypes.cast(pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    return ctypes.WINFUNCTYPE(result_type, ctypes.c_void_p, *argument_types)(vtable[index])


def release(pointer):
    if pointer:
        com_method(pointer, 2, wintypes.ULONG)(pointer)


def endpoint_record(device, ole32, friendly_key):
    raw_id = ctypes.c_void_p()
    props = ctypes.c_void_p()
    try:
        get_id = com_method(device, 5, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p))
        if get_id(device, ctypes.byref(raw_id)) or not raw_id:
            raise OSError("Cannot identify capture endpoint")
        endpoint_id = ctypes.wstring_at(raw_id)
        open_store = com_method(device, 4, ctypes.c_long, wintypes.DWORD,
                                ctypes.POINTER(ctypes.c_void_p))
        if open_store(device, 0, ctypes.byref(props)):
            raise OSError("Cannot read capture endpoint")
        value = PROPVARIANT()
        get_value = com_method(props, 5, ctypes.c_long, ctypes.POINTER(PROPERTYKEY),
                               ctypes.POINTER(PROPVARIANT))
        try:
            if get_value(props, ctypes.byref(friendly_key), ctypes.byref(value)) or value.vt != 31:
                raise OSError("Cannot name capture endpoint")
            name = (value.pwszVal or "").strip()
            if not name or not endpoint_id:
                raise OSError("Empty capture endpoint identity")
            return {"id": endpoint_id, "name": name}
        finally:
            ole32.PropVariantClear(ctypes.byref(value))
    finally:
        release(props)
        if raw_id:
            ole32.CoTaskMemFree(raw_id)


def get_windows_active_capture_endpoints():
    """List all active capture endpoint IDs/names, or None if verification failed."""
    if sys.platform != "win32":
        return None
    enumerator = ctypes.c_void_p()
    collection = ctypes.c_void_p()
    ole32 = None
    initialized = False
    try:
        ole32 = ctypes.WinDLL("ole32")
        ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, wintypes.DWORD]
        ole32.CoInitializeEx.restype = ctypes.c_long
        ole32.CoUninitialize.argtypes = []
        ole32.CoUninitialize.restype = None
        ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
        ole32.CoTaskMemFree.restype = None
        ole32.PropVariantClear.argtypes = [ctypes.POINTER(PROPVARIANT)]
        ole32.CoCreateInstance.argtypes = [
            ctypes.POINTER(GUID), ctypes.c_void_p, wintypes.DWORD,
            ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)]
        ole32.CoCreateInstance.restype = ctypes.c_long

        hr = ole32.CoInitializeEx(None, 2)
        initialized = hr in (0, 1)
        if not initialized and hr != -2147417850:  # RPC_E_CHANGED_MODE: COM already initialized.
            return None
        clsid = GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}")
        iid = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
        friendly = PROPERTYKEY(GUID("{A45C254E-DF1C-4EFD-8020-67D146A850E0}"), 14)
        if ole32.CoCreateInstance(ctypes.byref(clsid), None, 23, ctypes.byref(iid),
                                  ctypes.byref(enumerator)):
            return None
        enum = com_method(enumerator, 3, ctypes.c_long, wintypes.DWORD, wintypes.DWORD,
                          ctypes.POINTER(ctypes.c_void_p))
        # eCapture, DEVICE_STATE_ACTIVE. Disabled/disconnected/render endpoints excluded.
        if enum(enumerator, 1, 1, ctypes.byref(collection)):
            return None
        count = wintypes.UINT()
        if com_method(collection, 3, ctypes.c_long, ctypes.POINTER(wintypes.UINT))(
                collection, ctypes.byref(count)):
            return None
        item = com_method(collection, 4, ctypes.c_long, wintypes.UINT,
                          ctypes.POINTER(ctypes.c_void_p))
        endpoints = []
        for i in range(count.value):
            device = ctypes.c_void_p()
            try:
                if item(collection, i, ctypes.byref(device)) or not device:
                    return None
                endpoints.append(endpoint_record(device, ole32, friendly))
            finally:
                release(device)
        return endpoints
    except Exception:
        # Partial results cannot establish uniqueness: do not guess a microphone.
        return None
    finally:
        release(collection)
        release(enumerator)
        if initialized:
            ole32.CoUninitialize()


def get_windows_wave_inputs():
    """WinMM endpoint IDs and exact legacy names, no waveInOpen or recording.

    DRV_QUERYFUNCTIONINSTANCEID(SIZE), Microsoft Endpoint ID Strings /
    Device Roles for Legacy Windows Multimedia Applications.
    """
    if sys.platform != "win32":
        return None
    try:
        winmm = ctypes.WinDLL("winmm")
        winmm.waveInGetNumDevs.restype = wintypes.UINT
        winmm.waveInGetDevCapsW.argtypes = [
            ctypes.c_size_t, ctypes.POINTER(WAVEINCAPS), wintypes.UINT]
        winmm.waveInGetDevCapsW.restype = wintypes.UINT
        winmm.waveInMessage.argtypes = [
            ctypes.c_void_p, wintypes.UINT, ctypes.c_size_t, ctypes.c_size_t]
        winmm.waveInMessage.restype = wintypes.UINT
        result = []
        for i in range(winmm.waveInGetNumDevs()):
            caps = WAVEINCAPS()
            size = ctypes.c_size_t()
            if winmm.waveInGetDevCapsW(i, ctypes.byref(caps), ctypes.sizeof(caps)):
                return None
            if winmm.waveInMessage(i, 0x0812, ctypes.addressof(size), 0):
                return None
            if not 2 <= size.value <= 65536 or size.value % ctypes.sizeof(ctypes.c_wchar):
                return None
            buffer = ctypes.create_unicode_buffer(size.value // ctypes.sizeof(ctypes.c_wchar))
            if winmm.waveInMessage(i, 0x0811, ctypes.addressof(buffer), size.value):
                return None
            if not buffer.value or not caps.szPname.strip():
                return None
            result.append({"id": buffer.value, "name": caps.szPname.strip()})
        return result
    except Exception:
        return None


def get_routes(audio):
    routes = []
    for index in range(audio.get_device_count()):
        device = audio.get_device_info_by_index(index)
        name = str(device.get("name", "")).strip()
        if not name or int(device.get("maxInputChannels", 0)) <= 0:
            continue
        host = None
        try:
            host = audio.get_host_api_info_by_index(device["hostApi"])["type"]
        except Exception:
            pass
        routes.append({"index": index, "name": name, "host": host})
    return routes


def default_choices(available, empty=False):
    choices = {"default_microphone": {"index": None, "name": None, "kind": "default",
                                       "available": available}}
    if empty:
        choices["no_microphones"] = {"index": None, "name": None, "kind": "empty",
                                      "available": False}
    return choices


def unique_label(choices, label):
    base = label
    n = 2
    while label in choices:
        label = f"{base} ({n})"
        n += 1
    return label


def build_windows_options(active, routes, wave_inputs):
    if not active or len({e["id"] for e in active}) != len(active):
        return default_choices(False, empty=True)
    names, port_routes, waves, waves_by_id = (defaultdict(list) for _ in range(4))
    for endpoint in active:
        names[normalize_audio_name(endpoint["name"])].append(endpoint)
    for route in routes:
        name = normalize_audio_name(route["name"])
        if name not in ALIASES:
            port_routes[(route["host"], name)].append(route)
    for wave in wave_inputs or []:
        waves[normalize_audio_name(wave["name"])].append(wave)
        waves_by_id[wave["id"]].append(wave)

    choices = default_choices(bool(routes))
    for name, group in sorted(names.items()):
        for position, endpoint in enumerate(sorted(group, key=lambda e: e["id"]), 1):
            candidates = []
            if len(group) == 1:
                for host in (WASAPI, DIRECTSOUND):
                    matches = port_routes[(host, name)]
                    if len(matches) == 1:
                        candidates += matches
            # Match MME through WinMM's endpoint ID and exact truncated API name.
            # A repeated legacy name cannot prove which PortAudio route is which;
            # neither PortAudio index order nor substring matching can resolve it.
            for wave in waves_by_id[endpoint["id"]]:
                wave_name = normalize_audio_name(wave["name"])
                matches = port_routes[(MME, wave_name)]
                if len(waves[wave_name]) == 1 and len(matches) == 1:
                    candidates += matches
            candidates.sort(key=lambda r: (PRIORITY.index(r["host"]), r["index"]))
            index = candidates[0]["index"] if candidates else None
            display = endpoint["name"]
            label = display if len(group) == 1 else f"{display} · {position}"
            label = unique_label(choices, label)
            choices[label] = {
                "index": index, "name": display, "endpoint_id": endpoint["id"],
                "duplicate": len(group) > 1, "available": index is not None,
                "legacy_indices": sorted({r["index"] for r in candidates}),
                "label": label,
            }
    return choices


def build_other_options(routes):
    """No portable endpoint ID API outside Windows: keep distinct input routes."""
    choices = default_choices(bool(routes), empty=not routes)
    groups = defaultdict(list)
    for route in routes:
        groups[normalize_audio_name(route["name"])].append(route)
    for group in groups.values():
        for route in group:
            name, index = route["name"], route["index"]
            label = unique_label(choices, f"{name} [#{index}]" if len(group)>1 else name)
            choices[label] = {"index": index, "name": name, "duplicate": len(group)>1,
                              "available": True, "legacy_indices": [index], "label": label}
    return choices


def endpoint_signature(active):
    return None if active is None else sorted((e["id"], e["name"]) for e in active)


@contextmanager
def device_snapshot(audio=None):
    """Keep the PortAudio device list initialized until a selected stream is open/closed."""
    import speech_recognition as sr
    windows = sys.platform == "win32"
    before = get_windows_active_capture_endpoints() if windows else None
    owned = audio is None
    choices = default_choices(False, empty=True)
    try:
        if not windows or before:
            if owned:
                audio = sr.Microphone.get_pyaudio().PyAudio()
            routes = get_routes(audio)
            if windows:
                wave_inputs = get_windows_wave_inputs()
                after = get_windows_active_capture_endpoints()
                if endpoint_signature(before) == endpoint_signature(after):
                    choices = build_windows_options(after, routes, wave_inputs)
            else:
                choices = build_other_options(routes)
    except Exception:
        # A failed enumeration is not permission to start on some other device.
        choices = default_choices(False, empty=True)
    try:
        yield choices
    finally:
        if owned and audio is not None:
            audio.terminate()


def get_microphone_options(audio=None):
    with device_snapshot(audio) as choices:
        return choices
