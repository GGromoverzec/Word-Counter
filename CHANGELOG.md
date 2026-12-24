# Changelog

## 1.6.0-rc7 — pre-release

- Signal desktop interface, local theme assets and a portable-folder layout
  replacing the older single-file packaging approach.
- Accurate whole-word and phrase matching, repeated and non-overlapping
  occurrences; independent interface/recognition languages.
- More predictable Start/Stop and isolated recognition sessions.
- Recoverable local JSON settings and rotating technical log; recognition
  journal is limited and memory-only.
- Undo for the latest automatic increment, optional Windows global shortcut,
  green OBS overlay and stable window sizing.
- Windows capture endpoint identity, active input deduplication and no silent
  substitution when an input is unavailable or ambiguous.
- Google-only speech recognition via HTTPS with first-use consent. No local
  recognition model, local model download or automatic HTTP fallback.
- Matching Signal executable/window icon and a local mascot Easter egg, with
  sound suppressed while a microphone session is active or being prepared.
- Automated regression tests and Windows portable build verification.
  Actual Google service availability, general recognition accuracy and
  native macOS/Linux packages are not established by the automated tests.

## 1.5.0

- Microphone selection, custom labels, manual non-negative count and reset.
- Recognition journal, 40-entry limit, local settings and overlay.
- Improved Start/Stop behavior, microphone filtering, UI language handling
  and portable Windows launch.
- Previous source remains available as [WordCounter_1.5.0.py](legacy/WordCounter_1.5.0.py).