"""Assemble a model-free Google-only package. No network access or overwrite."""
import argparse
import hashlib
import math
from importlib import metadata
from pathlib import Path
import shutil
import sys
import struct
import wave
import zlib
from zipfile import ZipFile, ZIP_DEFLATED

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
STEM = "WordCounter-1.6.0-rc7-Windows-x64-Google"

RUNTIME_NOTICE_PACKAGES = ("customtkinter", "darkdetect", "packaging",
                           "SpeechRecognition", "PyAudio", "typing_extensions",
                           "setuptools", "pyinstaller", "pyinstaller-hooks-contrib",
                           "altgraph", "pefile", "pywin32-ctypes")
BASE_NOTICES = ("Tcl", "Tk", "Roboto", "PortAudio")
OFFLINE_PACKAGES = frozenset(("torch", "torchaudio", "tensorflow", "transformers",
                              "whisper", "faster_whisper", "ctranslate2", "onnxruntime",
                              "numpy", "scipy", "av", "huggingface_hub", "hf_xet",
                              "tokenizers", "safetensors", "pocketsphinx", "vosk",
                              "soundfile", "librosa"))


# The exact upstream FLAC executable supplied by SpeechRecognition's tested
# Windows wheel is the official Xiph Win32 1.3.2 binary. Keep its matching
# source alongside every distributable package, not just a license link.
FLAC_WIN32_SHA256 = "0fcc96b4c0dc7990ab0c39dbfbc82faed366c5888f0f4a33f464ea3b79b7f085"
FLAC_SOURCES = {
    "flac-1.3.2.tar.xz": "91cfc3ed61dc40f47f050a109b08610667d73477af6ef36dcad31c31a4a8d53f",
}

MASCOT_REQUIRED = ("mascot-head.png", "mascot-attribution.txt")
MASCOT_AUDIO = "mascot-meow.wav"


def validate_mascot_assets(folder):
    """Check only canonical Easter-egg assets, without playing any audio."""
    image = folder / MASCOT_REQUIRED[0]
    attribution = folder / MASCOT_REQUIRED[1]
    if not image.is_file() or not 45 <= image.stat().st_size <= 4*1024*1024:
        raise ValueError("Missing or oversized mascot PNG")
    data = image.read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("Mascot image is not PNG")
    offset = 8
    width = height = 0
    saw_data = False
    ended = False
    while offset + 12 <= len(data):
        size, kind = struct.unpack_from(">I4s", data, offset)
        stop = offset + 8 + size
        if stop+4 > len(data):
            raise ValueError("Truncated mascot PNG")
        chunk = data[offset+8:stop]
        crc = struct.unpack_from(">I", data, stop)[0]
        if zlib.crc32(kind+chunk) != crc:
            raise ValueError("Corrupt mascot PNG")
        if offset == 8:
            if kind != b"IHDR" or size != 13:
                raise ValueError("Missing PNG dimensions")
            width, height, depth, color, comp, filt, interlace = struct.unpack(">IIBBBBB", chunk)
            if not (1 <= width <= 2048 and 1 <= height <= 2048
                    and color in (2, 3, 6) and comp == filt == 0 and interlace in (0, 1)):
                raise ValueError("Unsupported mascot image")
        if kind == b"acTL":
            raise ValueError("Expected static mascot PNG")
        if kind == b"IDAT":
            saw_data = True
        offset = stop + 4
        if kind == b"IEND":
            ended = size == 0 and offset == len(data)
            break
    if not (width and height and saw_data and ended):
        raise ValueError("Incomplete mascot PNG")
    if not attribution.is_file() or not 1 <= attribution.stat().st_size <= 16384:
        raise ValueError("Missing mascot attribution")
    if not attribution.read_text(encoding="utf8").strip():
        raise ValueError("Empty mascot attribution")

    names = list(MASCOT_REQUIRED)
    details = {"mascot_png": [width, height], "meow_present": False}
    clip = folder / MASCOT_AUDIO
    if clip.exists():
        if not clip.is_file() or not 44 <= clip.stat().st_size <= 4*1024*1024:
            raise ValueError("Missing or oversized meow WAV")
        with wave.open(str(clip), "rb") as f:
            channels, width, rate, frames, compression, _ = f.getparams()
            if compression != "NONE" or channels not in (1, 2) or width != 2:
                raise ValueError("Meow must be a PCM WAV")
            if not (8000 <= rate <= 192000 and 0.25 <= frames / rate <= 2.00):
                raise ValueError("Unexpected meow duration or sample rate")
            pcm = f.readframes(frames)
            if len(pcm) != frames * width * channels:
                raise ValueError("Truncated meow WAV")
            peak = max(abs(sample) for (sample,) in struct.iter_unpack("<h", pcm))
            if not 0 < peak < 32767:
                raise ValueError("Meow is silent or clipped")
            details.update(meow_peak_dbfs=round(20*math.log10(peak/32768), 2),
                           meow_present=True, meow_seconds=round(frames/rate, 3),
                           meow_channels=channels, meow_rate=rate)
        names.append(MASCOT_AUDIO)
    return tuple(names), details

def digest(file):
    with file.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def unexpected_payload(name):
    parts = name.replace("\\", "/").lower().split("/")
    for part in parts:
        root = part.replace("-", "_")
        if root in ("models", "model", "pocketsphinx_data", "cache"):
            return True
        if any(root == bad or root.startswith((bad + ".", bad + "_", bad + "-"))
               for bad in OFFLINE_PACKAGES):
            return True
        if root.startswith(("cudnn", "cublas", "cudart", "libiomp", "libavcodec",
                            "libavformat", "libavutil", "libswresample", "libswscale",
                            "opencv", "mkl_", "settings.json", "wordcounter.log",
                            "self_test.json", "model.bin", "model_lock.json",
                            "tokenizer.json", "vocabulary.txt", "vocabulary.json")):
            return True
        if root.endswith((".onnx", ".gguf", ".safetensors", ".pt", ".pth", ".tflite", ".ckpt")):
            return True
    return False


def verify_flac_corresponding_source(out):
    helper = out / "_internal" / "speech_recognition" / "flac-win32.exe"
    if not helper.is_file() or digest(helper) != FLAC_WIN32_SHA256:
        raise ValueError("FLAC helper differs from the verified upstream binary")
    sources = out / "LICENSES" / "FLAC" / "source"
    for name, sha256 in FLAC_SOURCES.items():
        file = sources / name
        if not file.is_file() or digest(file) != sha256:
            raise ValueError("Missing or mismatched corresponding source: " + name)
    if not (out / "LICENSES" / "FLAC" / "SOURCE.txt").is_file():
        raise ValueError("Missing FLAC source provenance notice")

def verify_payload(out):
    """Check physical assets and EXE's embedded module inventory."""
    from PyInstaller.archive.readers import CArchiveReader

    paths = [f.relative_to(out).as_posix() for f in out.rglob("*")]
    unexpected = [name for name in paths if unexpected_payload(name)]
    if unexpected:
        raise ValueError("Unexpected offline or personal payload: " + ", ".join(unexpected[:10]))
    verify_flac_corresponding_source(out)
    archive = CArchiveReader(out / "WordCounter.exe")
    modules = archive.open_embedded_archive("PYZ.pyz").toc
    bad_modules = [name for name in modules if name.split(".")[0] in OFFLINE_PACKAGES]
    if bad_modules:
        raise ValueError("Offline modules in frozen executable: " + ", ".join(bad_modules[:10]))
    if "speech_recognition.recognizers.google" not in modules:
        raise ValueError("Missing Google adapter in frozen executable")
    return len(modules)


def notices(out, extra):
    licenses = out / "LICENSES"
    licenses.mkdir()
    shutil.copyfile(Path(sys.base_prefix) / "LICENSE.txt", licenses / "Python.txt")
    for name in BASE_NOTICES:
        shutil.copy2(extra / (name + ".txt"), licenses)
    flac = licenses / "FLAC"
    sources = flac / "source"
    sources.mkdir(parents=True)
    for name, sha256 in FLAC_SOURCES.items():
        src = extra / "sources" / name
        if not src.is_file() or digest(src) != sha256:
            raise ValueError("Missing or mismatched upstream source: " + name)
        shutil.copy2(src, sources / name)
    shutil.copy2(extra / "FLAC-SOURCE.txt", flac / "SOURCE.txt")
    versions = []
    for name in RUNTIME_NOTICE_PACKAGES:
        dist = metadata.distribution(name)
        versions.append(dist.name + "==" + dist.version)
        for f in dist.files or ():
            if not any(k in f.name.lower() for k in ("license", "licence", "copying", "notice")):
                continue
            if f.suffix.lower() in (".py", ".pyc", ".pyd", ".dll"):
                continue
            src = Path(dist.locate_file(f))
            if not src.is_file():
                continue
            dest = licenses / dist.name / f.name
            dest.parent.mkdir(exist_ok=True)
            if dest.exists():
                dest = dest.with_name(digest(src)[:10] + "-" + dest.name)
            shutil.copyfile(src, dest)
    if not (licenses / "SpeechRecognition" / "LICENSE-FLAC.txt").is_file():
        raise ValueError("Missing FLAC notice")
    (licenses / "build-environment.txt").write_text(
        sys.version + "\n" + "\n".join(sorted(versions, key=str.lower)) + "\n", encoding="utf8")
    shutil.copy2(HERE / "THIRD-PARTY.txt", licenses)


def assemble(build, extra, release):
    out = release / "WordCounter"
    out.mkdir(parents=True, exist_ok=False)
    shutil.copytree(build / "_internal", out / "_internal")
    shutil.copy2(build / "WordCounter.exe", out)
    (out / "locales").mkdir()
    for lang in ("uk", "ru", "en"):
        shutil.copy2(ROOT / "src" / "locales" / (lang + ".json"), out / "locales")
    (out / "assets").mkdir()
    mascot_names, mascot_info = validate_mascot_assets(ROOT / "assets")
    if not mascot_info["meow_present"]:
        raise ValueError("RC7 meow asset is required")
    for name in ("signal-icon.png", "signal-icon.ico") + mascot_names:
        shutil.copy2(ROOT / "assets" / name, out / "assets")
    if validate_mascot_assets(out / "assets")[1] != mascot_info:
        raise ValueError("Mascot payload mismatch")
    print("Mascot assets:", mascot_info)
    shutil.copy2(ROOT / "LICENSE", out)
    for name in ("README-UA.txt", "README-RU.txt", "README-EN.txt", "GOOGLE.md", "RELEASE-NOTES.txt"):
        shutil.copy2(HERE / name, out)
    notices(out, extra)
    print("Frozen modules:", verify_payload(out))
    files = sorted(f for f in out.rglob("*") if f.is_file())
    manifest = out / "MANIFEST.sha256"
    manifest.write_text("".join(digest(f) + "  " + f.relative_to(out).as_posix() + "\n"
                                for f in files), encoding="utf8", newline="\n")
    files.append(manifest)
    archive = release / (STEM + ".zip")
    with ZipFile(archive, mode="x", compression=ZIP_DEFLATED, compresslevel=5) as z:
        for f in files:
            z.write(f, f.relative_to(release).as_posix())
    size = sum(f.stat().st_size for f in files)
    print("Folder", len(files), size, "Manifest", digest(manifest))
    print(archive.name, archive.stat().st_size, digest(archive))
    (ROOT / "work/Payload.cs").write_text(
        'static class Payload { public const string Digest = "' + digest(archive).upper() +
        '"; public const int Size = ' + str((size + 999999) // 1000000) + '; }\n')


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for name in ("build", "notices", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    assemble(args.build, args.notices, args.output)