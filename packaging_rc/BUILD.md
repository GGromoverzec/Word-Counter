# Build WordCounter 1.6.0-rc7

The tested application target is Windows x64. Build locally from a clean checkout into fresh
directories and never copy a live settings file, log, recording or model.
The build uses local project dependencies; no model or runtime download is
needed. This guide creates a **local unsigned package**, not a publication. Do not
publish a binary until the exact runtime and all third-party redistribution
requirements have been verified.

## Windows x64

For local development tests, use a compatible CPython x64 interpreter with
Tk 8.6. The existing Windows dependency lock was tested with Python 3.12.
For public binaries use only a verifiably public, redistributable runtime;
do not ship an IDE/assistant-internal Python runtime. A current public
build-only candidate is the Astral Python 3.13.18 distribution described
below; public binary licensing and full dependency testing remain separate.

Use a writable project directory and Windows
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
& $py -X utf8 -m unittest discover
& $py -X utf8 tests/smoke_ui.py
$env:PYINSTALLER_CONFIG_DIR = Join-Path $PWD "work/pi-cache"
& $py -B packaging_rc/make_icon.py --check
& $py -m PyInstaller --workpath work/pyi --distpath work/dist1 packaging_rc/WordCounter.rc.spec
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

## Public build-only runtime candidate

The public Astral Python Build Standalone project supplies a redistributable
CPython 3.13.18 x64 archive (not a PSF installer). The December 11, 2026
non-free-threaded install-only artifact is:

https://github.com/astral-sh/python-build-standalone/releases/download/20261211/cpython-3.13.18%2B20261211-x86_64-pc-windows-msvc-install_only.tar.gz

SHA-256:
b2beeb6595d743546592a04c476f80b0f840073c04f281993b07499f7c80fa9e

Verify the SHA-256 before extracting in an ignored local build directory.
The archive was checksum-verified and imports Tk 8.6 and OpenSSL 3.5.10.
Do not redistribute the archive or a derived EXE simply on that basis:
check the exact build metadata, third-party notices, Microsoft runtime
redistribution rights and compatible public dependency wheels before a
public release. The Python 3.13-specific dependency and full binary audit
remain separate from the source-only reorganization.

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