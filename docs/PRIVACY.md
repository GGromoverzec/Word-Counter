# Privacy and speech service

WordCounter is a local desktop counter that uses an online speech recognizer.
When a user starts a microphone session after confirming consent, speech
snippets are encoded as FLAC and sent over HTTPS to Google's **legacy speech
recognition service** by SpeechRecognition. The selected language accompanies
the request. The returned text is used locally to count configured phrases.

This is not an official commercial Google Cloud Speech-to-Text integration.
The upstream library provides generic access useful for testing and personal
use; availability, policies, quotas and access can change or be withdrawn.
The repository does not include a private account's API key or credentials.
There is no local recognition fallback or intentional plain-HTTP fallback.
Use the service only in a way consistent with applicable provider terms and
the microphone participants' consent. Review [Google's privacy
policy](https://policies.google.com/privacy) and [SpeechRecognition's
documentation](https://github.com/Uberi/speech_recognition) for further context.

- Device discovery reads input metadata; it does not start recording.
- A new profile or migrated offline profile asks for consent before the first
  Google recognition session. The Engine page retains the online-mode notice.
- Stop ends the app's capture session; it cannot retract audio already sent.
- Settings, backup and technical diagnostics are stored beside the program.
  They may include selected device information, language, phrases and count.
  The technical log does not store speech recordings or raw recognition text.
- The optional recognition journal holds up to 40 recent entries in memory,
  and can be disabled. Nothing in WordCounter can guarantee how Google
  handles or retains submitted audio.
- No local speech-model weights or runtime model download are bundled.
  Mascot assets are played locally and sound is suppressed while microphone
  sessions are active or pending.

Automated tests substitute microphone and Google responses. The package
self-test uses synthetic silence, a mocked Google reply and a Python socket
guard. No live recognition result or provider privacy compliance is inferred
from those tests. Do not include personal settings, diagnostics or recordings
when reporting issues or sharing a portable archive.