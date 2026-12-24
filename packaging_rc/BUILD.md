# Build WordCounter 1.6.0-rc7

The tested target is Windows x64. Build from a clean checkout into fresh
directories and never copy a live settings file, log, recording or model.
The build uses local project dependencies; no model or runtime download is
needed. This guide creates a **local unsigned package**, not a publication.

## Windows x64

Use CPython 3.12 x64 with Tk 8.6, a writable project directory, and Windows
.NET Framework 4.x with the Framework64 C# compiler for the optional
graphical extractor. The checked dependency lock is in
[windows.lock](windows.lock). It pins the development build dependencies,
not a bit-identical build guarantee.

From the repository root in PowerShell:

~~~powershell
py -3.12 -m venv .venv-rc
$py = ".venv-rc/Scripts/python.exe"
& $py -m pip install -r packaging_rc/windows.lock
& $py -m pip check
& $py -X utf8 -m unittest
& $py -X utf8 smoke_ui.py
$env:PYINSTALLER_CONFIG_DIR = Join-Path $PWD "work/pi-cache"
& $py -B packaging_rc/make_icon.py --check
& $py -m PyInstaller --workpath work/pyi --distpath work/dist1 WordCounter.rc.spec
& $py -X utf8 packaging_rc/assemble.py work/dist1/WordCounter packaging_rc/notices release-candidate
& ./packaging_rc/make-gui.ps1
& $py -X utf8 packaging_rc/verify_windows.py
~~~

Stop on any failed step. The checked-in notices provide Tcl, Tk, Roboto and
PortAudio license text; the assembler also copies interpreter and installed
distribution notices. See [third-party notes](THIRD-PARTY.txt) for binary
redistribution requirements.

The assembler produces `release-candidate/WordCounter` and a ZIP with the
whole portable folder, and generates a digest for the WinForms unpacker.
The application executable and extractor carry the same Signal icon.
The extractor is optional; the ZIP can be extracted using the OS's archive
utility. Do not overwrite an existing WordCounter folder.

The verifier checks SHA-256 for all files, PE icon resources, exact assets,
absence of local model/runtime files, extraction cancellation, overwrite
protection, Unicode-path relocation and two hidden EXE self-tests. By
default it does not enumerate real input devices; you may optionally run
`python packaging_rc/verify_windows.py --check-devices` to add read-only
endpoint count verification without opening a microphone stream.
Google test traffic is mocked; any Python socket connection is blocked.
No audio is played in these automated tests. They do not establish live
recognition accuracy, provider availability, or behavior on other computers.

## Other platforms

The Python/Tk source may be evaluated on other desktop platforms with native
Python 3.12, Tk, PortAudio development files, an appropriate compiler and
`requirements.txt`. Native PyInstaller builds require separate architecture-
specific dependency verification, native FLAC encoder support, appropriate
permission handling, and platform-specific archive/launch validation. The
Windows-specific endpoint deduplication, global shortcut and mascot sound
are not equivalent platform claims. Native macOS/Linux packages have not
been verified and are not produced by this Windows guide.

## Before distributing binaries

A successful local build does not settle redistribution rights. Verify the
exact dependency binaries, licenses, notices and corresponding-source
obligations before attaching any prebuilt executable or ZIP to a public
release. This repository update provides source and build tooling.