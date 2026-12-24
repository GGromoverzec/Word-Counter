# WordCounter 1.6.0-rc7

[Українська](docs/UKR_README.md) · [Русский](docs/RUS_README.md)

WordCounter is a desktop counter for spoken words and phrases, designed for
streams, games and other situations where repeated speech needs to be counted.
Version 1.6.0-rc7 is a **pre-release**, with the Signal interface and Google
speech recognition.

## Features

- Count whole words and phrases, including repeated non-overlapping matches.
- Independent Ukrainian, Russian and English interface/recognition languages.
- Start/Stop, manual count input, confirmation before reset, and Undo for the
  most recent automatic increment.
- Windows active microphone selection without duplicate audio-host routes;
  distinct devices with the same name stay separate. An unavailable or
  ambiguous selection is not silently replaced.
- Optional Windows global Undo shortcut and green OBS chroma-key overlay.
- Recognition journal (up to 40 recent entries in memory), optional logging,
  and local recoverable JSON settings.
- Portable Windows x64 folder build, Signal app icon and local mascot surprise.

## Run the source

Install Python 3.12, including Tk, and create a project virtual environment. On Windows:

~~~powershell
py -3.12 -m venv .venv
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
& .\.venv\Scripts\python.exe WordCounter_1.6.py
~~~

Select a microphone and recognition language, enter the phrases to count, and
press Start. The first use with a new profile (or migrated offline profile)
asks for permission to send snippets to Google.

## Portable build

A Windows x64 portable folder has been verified. Build it from the source using
the [Windows build guide](packaging_rc/BUILD.md), then start
`WordCounter.exe` inside the complete `WordCounter` folder. It does not
require a system Python installation. Do **not** copy only the EXE: keep
`_internal`, `assets` and `locales` beside it. Copy the whole folder to
move the app and its settings.

Use the Windows x64 ZIP or optional graphical unpacker from [Releases](https://github.com/GGromoverzec/Word-Counter/releases) once redistribution review is complete, or follow the local build guide. The
current source reorganization does not authorize distribution of new binary
artifacts until runtime and dependency licensing checks are cleared. macOS and
Linux require their own native dependencies, builds and testing; they have
not been verified for this pre-release.

## Privacy and availability

WordCounter recognizes speech online using SpeechRecognition's **legacy Google
recognizer**. Internet access is required. Audio snippets are sent to Google
over HTTPS only during a user-started recognition session after consent.
The upstream generic test access may be restricted or revoked; there is no
guarantee of service availability or commercial API support. No local model
or automatic alternate recognizer is included.

Settings/backup and the technical log stay in the portable folder; the
recognition journal is memory-only. Do not share a live folder containing
your personal settings. Read [privacy and service details](docs/PRIVACY.md).

## Tests and license

Run `python -m unittest discover` and `python tests/smoke_ui.py` in the project environment.
The automated checks use mocked recognition and audio devices; they do not
establish live Google accuracy or microphone reliability on other machines.

The software is licensed under [MIT](LICENSE). The supplied mascot artwork and
audio are distributed with permission separately; see
[asset credits](assets/mascot-attribution.txt).
[Third-party and binary-distribution notes](packaging_rc/THIRD-PARTY.txt).

Project layout: `src/` runtime and locales, `assets/` icons and mascot,
`tests/` automated checks, `packaging_rc/` Windows build tooling,
`docs/` translated guides and privacy, `legacy/` previous source.

See [CHANGELOG.md](CHANGELOG.md) for the version history. The original
[1.5.0 source](legacy/WordCounter_1.5.0.py) remains available.