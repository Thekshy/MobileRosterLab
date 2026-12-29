"""Build a complete synthetic directory without game files."""
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

import portraitcheck as pc


def block(content):
    payload = zlib.compress(content)
    return struct.pack(">4sIII", b"ZLIB", len(content), 16 + len(payload), 0) + payload


def fixture():
    directory, archive = bytearray(0x1BB90 + 2362 * 32), bytearray()
    image = block(b"imaginary")
    for n in range(2362):
        key = zlib.crc32(("%04d" % n).encode("ascii"))
        metadata = block(struct.pack("<I", key) + b"synthetic")
        struct.pack_into("<I", directory, 0x4A80 + 32*n, key)
        struct.pack_into("<4Q", directory, 0x1BB90 + 32*n,
                         len(archive), len(metadata), len(archive)+len(metadata), len(image))
        archive.extend(metadata + image)
    return directory, archive


class PortraitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory, cls.archive = fixture()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.iff = self.root / "portrait.iff"
        self.cdf = self.root / "portrait.cdf"
        self.table = self.root / "references.csv"
        self.iff.write_bytes(self.directory)
        self.cdf.write_bytes(self.archive)

    def test_batch(self):
        keys = pc.catalog(self.iff, self.cdf)
        self.assertEqual(len(keys), 2362)
        self.table.write_text("player,portrait_id\na,3\nb,0003\nc,65535\nd,2361\n")
        result = pc.compare_csv(self.table, keys)
        self.assertEqual(result["missing"], {65535: [4]})
        self.assertEqual(result["shared"], {3: [2, 3]})
        self.assertEqual(result["unique_ids"], 3)
        self.assertEqual(result["rows"], 4)

    def test_directory_offsets_keys_lengths(self):
        for offset in [0x4A80, 0x1BB90, 0x1BB98, 0x1BBA0, 0x1BBA8]:
            changed = self.directory.copy()
            changed[offset] ^= 1
            self.iff.write_bytes(changed)
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                pc.catalog(self.iff, self.cdf)
        self.iff.write_bytes(self.directory[:-1])
        with self.assertRaises(ValueError):
            pc.catalog(self.iff, self.cdf)

    def test_stream_bounds(self):
        for offset in [0, 4, 8, -1]:
            changed = self.archive.copy()
            changed[offset] ^= 1
            self.cdf.write_bytes(changed)
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                pc.catalog(self.iff, self.cdf)
        for invalid in (self.archive[:-1], self.archive+b"x"):
            self.cdf.write_bytes(invalid)
            with self.assertRaises(ValueError):
                pc.catalog(self.iff, self.cdf)

    def test_csv_failures(self):
        for text in ("id\n5", "portrait_id\n-1", "portrait_id\n65536", "portrait_id\n",
                     "portrait_id,portrait_id\n1,1", "name,portrait_id\nempty"):
            self.table.write_text(text)
            with self.subTest(text=text), self.assertRaises(ValueError):
                pc.compare_csv(self.table, set())

    def test_cli_readonly(self):
        args = [sys.executable, "-B", pc.__file__, self.iff, self.cdf, "--csv", self.table]
        for number, code in [(12, 0), (3999, 1)]:
            self.table.write_text(f"portrait_id\n{number}\n{number}\n")
            snapshot = {p.name: p.read_bytes() for p in self.root.iterdir()}
            run = subprocess.run(args, capture_output=True)
            self.assertEqual(run.returncode, code, run.stdout)
            self.assertEqual(json.loads(run.stdout)["streams"], 4724)
            self.assertEqual(snapshot, {p.name: p.read_bytes() for p in self.root.iterdir()})
