# Google speech recognition (online only)

WordCounter 1.6.0-rc7 uses the legacy Google recognizer in SpeechRecognition.
After consent and an explicit Start, captured speech snippets are sent to
Google via HTTPS. Internet is required. The generic test access supplied by
the upstream library can be restricted or revoked; this is not an official
commercial Google Cloud Speech-to-Text integration.

The input metadata scan does not record. No local model or model downloader,
automatic alternate recognizer, or intentional HTTP fallback is included.
The Engine page retains the notice. Google controls service availability
and submitted-data handling; WordCounter does not guarantee retention
policies or recognition accuracy.

The portable package stores settings, backup and technical logs beside the
EXE. The optional recognition journal is memory-only, limited to 40 recent
lines. Never share a folder containing personal settings, diagnostics or
recordings.

The automated tests substitute Google responses and use synthetic silence
with sockets blocked. They do not verify actual microphone input or access
to the live service. See https://policies.google.com/privacy and the
SpeechRecognition documentation at https://github.com/Uberi/speech_recognition.