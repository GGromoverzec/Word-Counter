import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import storage
from diagnostics import Diagnostics
from session import Session
from tests.test_wordcounter import until


def burst(cancel, pipe):
    for i in range(500):
        pipe.send(("text", i))
    pipe.close()


class Queue(unittest.TestCase):
    def test_bounded_fifo(self):
        s = Session(burst)
        received = []

        def tick():
            before = len(received)
            s.poll(lambda k, v: received.append(v) if k == "text" else None)
            self.assertLessEqual(len(received) - before, 32)

        s.start()
        until(lambda: s.process is None, tick)
        self.assertEqual(received, list(range(500)))


class Portable(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "settings.json"
        self.store = storage.Store(self.path)
        self.data = self.store.load()

    def test_old_format_unicode_restart(self):
        root = self.root / ("лічильник" * 14) / ("記録" * 65)
        path = storage.portable_path(root)
        path.parent.mkdir(parents=True)
        self.addCleanup(path.parent.parent.rmdir)
        import shutil
        self.addCleanup(shutil.rmtree, path.parent)
        self.assertGreater(len(str(path)), 260)
        old = dict(count=42, phrases=["п’ять"], extension={"未知": [1, True]})
        path.write_text(json.dumps(old), encoding="utf-8-sig")
        store = storage.Store(path)
        data = store.load()
        self.assertEqual(data["count"], 42)
        self.assertEqual(data["ui_lang"], "ua")
        store.save(data)
        self.assertEqual(storage.Store(path).load(), storage.defaults() | old)

    def test_bad_input_never_overwritten(self):
        for raw in (b'{"count":', b'[]', b'{"count":-1}', b'{"phrases":[2]}',
                    b'{"count":1,"count":2}', b'{"ui_lang":"?"}', b'\xff'):
            self.path.write_bytes(raw)
            self.store.backup.write_bytes(b"also broken")
            self.store.load()
            self.assertEqual(self.store.notice, "blocked")
            with self.assertRaises(PermissionError):
                self.store.save(self.data)
            self.assertEqual(self.path.read_bytes(), raw)
            self.assertEqual(self.store.backup.read_bytes(), b"also broken")

    def test_recover_and_archive(self):
        self.store.save(dict(count=7, extra=3))
        self.store.save(dict(count=8, extra=3))
        self.path.write_bytes(b"broken")
        data = self.store.load()
        self.assertEqual(self.store.notice, "recovered")
        self.assertEqual(data["count"], 7)
        self.store.save(data)
        self.assertEqual(next(self.root.glob("*.corrupt-*")).read_bytes(), b"broken")
        self.assertEqual(storage.Store(self.path).load()["extra"], 3)
        self.path.unlink()
        self.assertEqual(self.store.load()["count"], 7)
        self.assertEqual(self.store.notice, "recovered")

    def test_read_denied(self):
        with patch.object(Path, "read_bytes", side_effect=PermissionError):
            self.store.load()
        self.assertTrue(self.store.blocked)

    def test_write_denied(self):
        self.store.save(self.data)
        old = self.path.read_bytes()
        with patch("storage.tempfile.NamedTemporaryFile", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                self.store.save(dict(count=1))
        self.assertEqual(old, self.path.read_bytes())

    def test_interrupted_replace(self):
        self.store.save(self.data)
        old = self.path.read_bytes()
        original = os.replace

        def interrupt(src, dst):
            if dst == self.path:
                raise InterruptedError
            original(src, dst)

        with patch("storage.os.replace", side_effect=interrupt):
            with self.assertRaises(InterruptedError):
                self.store.save(dict(count=10))
        self.assertEqual(old, self.path.read_bytes())
        self.assertEqual(old, self.store.backup.read_bytes())
        self.assertFalse(list(self.root.glob("*.tmp")))
        self.store.save(dict(count=10))

    def test_partial_write(self):
        self.store.save(self.data)
        old = self.path.read_bytes()
        original = tempfile.NamedTemporaryFile

        def partial(**kwargs):
            stream = original(**kwargs)
            write = stream.write

            def fail(raw):
                write(raw[:5])
                raise OSError("full")

            stream.write = fail
            return stream

        with patch("storage.tempfile.NamedTemporaryFile", partial):
            with self.assertRaises(OSError):
                self.store.save(dict(count=42))
        self.assertEqual(old, self.path.read_bytes())
        self.assertFalse(list(self.root.glob("*.tmp")))

    def test_parallel(self):
        def save(i):
            self.store.save(dict(count=i, token=[i] * 100))

        with ThreadPoolExecutor(8) as pool:
            list(pool.map(save, range(60)))
        for path in (self.path, self.store.backup):
            data = storage.decode(path.read_bytes())
            self.assertEqual(data["token"], [data["count"]] * 100)

    def test_stale_instance(self):
        second = storage.Store(self.path)
        second.load()
        self.store.save(dict(count=23))
        with self.assertRaises(OSError):
            second.save(dict(count=2))
        self.assertEqual(second.load()["count"], 23)
        with storage.writer_lock(self.root / "settings.json.lock"):
            with self.assertRaises(OSError):
                second.save(dict(count=3))

    def test_read_only_log(self):
        log = Diagnostics(self.root)
        self.addCleanup(log.close)
        with patch.object(log.handler, "_open", side_effect=PermissionError):
            log.record("started", True)
        self.assertTrue(log.handler.disabled)

    def test_diagnostics(self):
        log = Diagnostics(self.root)
        self.addCleanup(log.close)
        log.record("session_error", False)
        log.record("private transcript", True)
        self.assertFalse(list(self.root.iterdir()))
        for _ in range(6000):
            log.record("session_error", True)
        log.close()
        files = list(self.root.glob("wordcounter.log*"))
        self.assertEqual(len(files), 3)
        for path in files:
            self.assertLessEqual(path.stat().st_size, 65536)
            self.assertNotIn(b"private", path.read_bytes())
