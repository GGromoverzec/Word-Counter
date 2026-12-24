# Google-only portable build on target OS; no ML model or inference runtime.
from pathlib import Path
import sys
from PyInstaller.utils.hooks import collect_data_files, copy_metadata

root = Path(SPECPATH).parent
base = Path(sys.base_prefix)
win = sys.platform == "win32"
datas = collect_data_files("customtkinter") + copy_metadata("SpeechRecognition")
binaries = []
if win:
    for lib in ("_tkinter.pyd", "tcl86t.dll", "tk86t.dll"):
        binaries.append((str(base / "DLLs" / lib), "."))
    for subdir, dest in (("tcl8.6", "_tcl_data"), ("tk8.6", "_tk_data")):
        datas.append((str(base / "tcl" / subdir), dest))

# The upstream SpeechRecognition package contains optional backend adapter
# wrappers imported together by __init__. Keep those wrappers so that Google
# is correctly registered; never collect their external model runtimes.
a = Analysis([str(root / "WordCounter_1.6.py")], pathex=[str(root / "src")],
             datas=datas, binaries=binaries,
             hiddenimports=["tkinter.ttk", "tkinter.font", "tkinter.filedialog",
                            "tkinter.constants", "speech_recognition.recognizers.google"]
                           + (["winsound"] if win else []),
             hookspath=[str(root / "packaging_rc/pyinstaller_hooks")] if win else [],
             excludes=["torch", "torchaudio", "tensorflow", "transformers",
                       "whisper", "faster_whisper", "ctranslate2", "onnxruntime",
                       "numpy", "scipy", "av", "huggingface_hub", "hf_xet",
                       "tokenizers", "safetensors", "pocketsphinx", "vosk",
                       "soundfile", "librosa", "openai", "cohere", "groq",
                       "google.cloud", "assemblyai", "requests", "httpx", "httpx2",
                       "pandas", "pytest", "IPython", "matplotlib"])
a.datas = [entry for entry in a.datas if "pocketsphinx-data" not in entry[0]
           and not (win and Path(entry[0]).name.startswith(("flac-linux", "flac-mac")))]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="WordCounter",
          console=False, upx=False, icon=str(root / "assets/signal-icon.ico") if win else None)
coll = COLLECT(exe, a.binaries, a.datas, name="WordCounter", upx=False)
if sys.platform == "darwin":
    app = BUNDLE(coll, name="WordCounter.app", bundle_identifier="org.wordcounter.portable",
                 info_plist={"NSMicrophoneUsageDescription": "Count spoken phrases after pressing Start; Google requires internet."})