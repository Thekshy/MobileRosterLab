"""End-to-end tests using generated data and a small, temporary OBB container."""

from contextlib import ExitStack, redirect_stderr, redirect_stdout
from hashlib import sha256
from io import StringIO
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch
import warnings
import zipfile
import zlib

import trade
import update

if __package__:
    from .test_trade import synthetic
else:
    from test_trade import synthetic


def checksum(data):
    return sha256(data).hexdigest()


def container(raw):
    """Build the test input and expected output independently of update.repack."""
    packed = zlib.compress(raw, 9)
    length = 152 + len(packed)
    capacity = 16 * 2048
    if length >= capacity:
        raise ValueError("synthetic fixture requires more roster space")
    section = bytearray(capacity)
    struct.pack_into(">I", section, 8, length)
    struct.pack_into("<I", section, 64, len(raw))
    struct.pack_into("<I", section, 80, 136)
    struct.pack_into("<I", section, 88, length-136)
    struct.pack_into(">4sIII", section, 136, b"ZLIB", len(raw), length-136, 6)
    section[152:length] = packed

    header = bytearray(44 * 2048)
    struct.pack_into("<I", header, 24, 3)
    struct.pack_into("<I", header, 40, 62)
    struct.pack_into("<4I", header, 248, 2048, 0, 17, 44)
    struct.pack_into("<4I", header, 264, length, 0, zlib.crc32(b"ROSTER.IFF"), 45)
    struct.pack_into("<4I", header, 280, 2048, 0, 0xFFFFFFFF, 61)
    return bytes(header) + b"P"*2048 + section + b"S"*2048


class UpdateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw, changed = synthetic(), synthetic(updated=True)
        cls.source_hash, cls.target_hash = checksum(raw), checksum(changed)
        cls.before, cls.after = container(raw), container(changed)

    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.input = self.root / update.FILENAME
        self.input.write_bytes(self.before)
        self.folder = self.root / "updated"
        self.output = self.folder / update.FILENAME
        self.log = stack.enter_context(redirect_stdout(StringIO()))
        stack.enter_context(patch.dict(trade.BASES, {self.source_hash: "synthetic"}))
        stack.enter_context(patch.dict(trade.TARGETS, {self.source_hash: self.target_hash}))
        stack.enter_context(patch.dict(update.BUILDS, {}, clear=True))
        self.recognize(self.before)

    def recognize(self, source, expected=None):
        # Only the test's in-memory allowlist changes. The real trade logic runs.
        update.BUILDS["synthetic"] = (len(source), checksum(source), expected or checksum(self.after))

    def cli(self, *args):
        with patch.object(sys, "argv", ["update.py", *map(str, args)]):
            update.main()

    def test_main_file_and_second_application(self):
        target = update.update(self.input)
        self.assertEqual(target, self.root / "r10" / update.FILENAME)
        self.assertEqual(checksum(target.read_bytes()), checksum(self.after))
        self.assertEqual(checksum(self.input.read_bytes()), checksum(self.before))
        self.assertIsNone(update.update(target, self.folder))
        self.assertFalse(self.folder.exists())

    def test_stored_zip_cli(self):
        archive = self.root / "migration.zip"
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_STORED) as z:
            z.writestr("unrelated.txt", b"not extracted")
            z.writestr(update.MEMBER, self.before)
        original = checksum(archive.read_bytes())
        self.cli(archive, "--output", self.folder)
        self.assertEqual(checksum(self.output.read_bytes()), checksum(self.after))
        self.assertEqual(checksum(archive.read_bytes()), original)
        self.assertEqual(list(self.folder.iterdir()), [self.output])
        self.assertFalse((self.root / "unrelated.txt").exists())

    def test_check_only_no_writes(self):
        with patch.object(trade, "apply", side_effect=AssertionError("unexpected trade")):
            self.cli(self.input, "--check", "--output", self.folder)
        self.assertIn("synthetic", self.log.getvalue())
        self.assertEqual(list(self.root.iterdir()), [self.input])
        self.assertEqual(checksum(self.input.read_bytes()), checksum(self.before))

    def test_wrong_result_digest_removes_only_new_copy(self):
        self.recognize(self.before, expected="0"*64)
        with self.assertRaisesRegex(ValueError, "结果"):
            update.update(self.input, self.folder)
        self.assertTrue(self.folder.is_dir())
        self.assertFalse(self.output.exists())
        self.assertEqual(checksum(self.input.read_bytes()), checksum(self.before))

    def test_interrupted_copy_is_removed(self):
        with patch.object(update.shutil, "copyfileobj", side_effect=OSError("interrupted")):
            with self.assertRaises(OSError):
                update.update(self.input, self.folder)
        self.assertFalse(self.output.exists())
        self.assertEqual(checksum(self.input.read_bytes()), checksum(self.before))

    def test_existing_file_and_input_cannot_be_overwritten(self):
        self.folder.mkdir()
        self.output.write_bytes(b"preserve me")
        for folder in (self.folder, self.root):
            with self.subTest(folder=folder.name), self.assertRaises(ValueError):
                update.update(self.input, folder)
        self.assertEqual(self.output.read_bytes(), b"preserve me")
        self.assertEqual(checksum(self.input.read_bytes()), checksum(self.before))

    def test_unknown_size_and_digest_rejected_in_cli(self):
        for bad in (b"short", b"!" + self.before[1:]):
            self.input.write_bytes(bad)
            with self.subTest(size=len(bad)), redirect_stderr(StringIO()), self.assertRaises(SystemExit) as err:
                self.cli(self.input, "--output", self.folder)
            self.assertEqual(err.exception.code, 1)
            self.assertFalse(self.folder.exists())
            self.assertEqual(checksum(self.input.read_bytes()), checksum(bad))

    def test_invalid_index_section_and_padding(self):
        start = 45 * 2048
        for field, at in (("sector count", 40), ("roster key", 272), ("reserved", 268),
                          ("raw size", start+64), ("marker", start+136),
                          ("compression", start+152), ("padding", 61*2048-1)):
            with self.subTest(field=field):
                bad = bytearray(self.before)
                bad[at] ^= 1
                self.recognize(bad)
                self.input.write_bytes(bad)
                with self.assertRaises((ValueError, zlib.error)):
                    update.update(self.input, self.folder)
                self.assertFalse(self.output.exists())

    def test_missing_duplicate_or_compressed_member(self):
        archive = self.root / "unsupported.zip"
        for count, method in ((0, zipfile.ZIP_STORED), (2, zipfile.ZIP_STORED),
                              (1, zipfile.ZIP_DEFLATED)):
            with self.subTest(count=count, method=method), warnings.catch_warnings():
                warnings.filterwarnings("ignore", message="Duplicate name:", category=UserWarning)
                with zipfile.ZipFile(archive, "w", compression=method) as z:
                    for _ in range(count):
                        z.writestr(update.MEMBER, self.before)
                with self.assertRaises(ValueError):
                    update.update(archive, self.folder)
                self.assertFalse(self.folder.exists())


if __name__ == "__main__":
    unittest.main()
