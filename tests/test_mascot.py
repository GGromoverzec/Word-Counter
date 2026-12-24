"""Sound contract without any real playback or microphone."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from tests import ROOT
import signal_ui


class SoundPolicy(unittest.TestCase):
    def setUp(self):
        self.sound = SimpleNamespace(PlaySound=Mock(), SND_FILENAME=0x20000,
                                     SND_ASYNC=1, SND_NODEFAULT=2)
        self.path = ROOT / "assets" / "mascot-meow.wav"

    def test_local_meow_is_async_no_fallback(self):
        self.assertTrue(self.path.is_file())
        with patch.dict(sys.modules, winsound=self.sound), patch.object(sys, "platform", "win32"):
            self.assertTrue(signal_ui.play_meow(self.path))
            self.sound.PlaySound.assert_called_once_with(
                str(self.path), self.sound.SND_FILENAME | self.sound.SND_ASYNC | self.sound.SND_NODEFAULT)
            signal_ui.stop_meow()
            self.sound.PlaySound.assert_called_with(None, 0)

    def test_player_failure_and_missing_sound_are_silent(self):
        with TemporaryDirectory() as temp, patch.dict(sys.modules, winsound=self.sound), \
                patch.object(sys, "platform", "win32"):
            self.assertFalse(signal_ui.play_meow(Path(temp) / "absent.wav"))
            self.sound.PlaySound.assert_not_called()
            self.sound.PlaySound.side_effect = RuntimeError("synthetic unavailable speaker")
            self.assertFalse(signal_ui.play_meow(self.path))
            self.sound.PlaySound.assert_called_once()
            signal_ui.stop_meow()
        with patch.object(sys, "platform", "linux"), patch.dict(sys.modules, winsound=self.sound):
            self.sound.PlaySound.reset_mock()
            self.assertFalse(signal_ui.play_meow(self.path))
            signal_ui.stop_meow()
            self.sound.PlaySound.assert_not_called()
