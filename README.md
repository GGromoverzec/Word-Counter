# WordCounter

WordCounter is a simple desktop app for counting specific spoken phrases through a microphone.

The app listens to speech, recognizes text, and increases the counter when one of the configured phrases is detected. It is useful for streams, games, local event tracking, or any situation where repeated voice commands need to be counted.

## Features

- Speech recognition through a microphone
- Custom phrase list
- Recognition language selection: Russian, Ukrainian, English
- Interface language selection: Ukrainian, Russian, English
- Microphone selection in settings
- Shows only active Windows input microphones
- Recognition log
- Option to enable or disable the log
- Log keeps only the last 40 lines
- Manual counter reset
- Manual counter value input
- Custom counter label text
- Overlay mode
- Remembers window size and position
- Automatic settings saving
- Runs without installing Python or extra libraries
- Single-file `.exe` build
- Custom app icon

## Changes From Version 1.2.4 to 1.5.0

### Added

- Microphone selection in settings.
- Saving selected microphone by both index and device name.
- Manual counter value input.
- Counter value validation: only whole numbers `0` and higher are accepted.
- Microphone filtering through the Windows Core Audio API.
- Portable-style launch without installing Python or libraries.
- Custom app icon.
- Option to enable or disable the log.
- Log limit of the last 40 lines.
- Window size and position persistence.
- Overlay mode button moved to the main screen.

### Fixed

- Unstable behavior during long app sessions.
- UI updates from the background listening thread.
- Multiple listening threads starting after pressing `START` several times.
- Delayed reaction when pressing `STOP`.
- Selected microphone resetting after changing the interface language.
- Overly large microphone list.
- Unnecessary devices such as `Microsoft Sound Mapper`, `Primary Sound Capture Driver`, `Stereo Mix`, `Line In`, and technical duplicates.
- `.exe` packaging issue with missing Tcl/Tk data.
- Console windows appearing on launch.
- Interface text encoding issues.

## Settings Location

In version 1.5.0, settings are stored next to the program:

`settings.json`

This makes it possible to move the app together with its settings to another computer.

## Launch

Download the archive or program folder and run:

`WordCounter_1.5.0.exe`

Python and extra libraries are not required.

## Version

Current version: `1.5.0`
