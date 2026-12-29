"""Make all fixtures in memory. These byte strings contain no game data."""
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

import facecheck


def fixture(extra=b"", tail=b"", truncate=False):
    data = bytearray(224)
    data[:4] = b"\x94\xef\x3b\xff"
    struct.pack_into("<I", data, 4, len(data))
    struct.pack_into("<I", data, 16, 2)
    for base, row in ((64, b"A"*23), (120, b"B"*31)):
        payload = zlib.compress(row)
        if base == 64:
            payload += extra
        elif truncate:
            payload = payload[:-1]
        length = 16 + len(payload)
        struct.pack_into("<I12xI4xI", data, base, len(row), len(data), length)
        data.extend(struct.pack(">4sIII", b"ZLIB", len(row), length, 5))
        data.extend(payload)
    data.extend(tail)
    struct.pack_into(">I", data, 8, len(data))
    return data


class CheckTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "model.IFF"

    def result(self, payload):
        self.path.write_bytes(payload)
        return facecheck.check_file(self.path)

    def test_zero_padding_ok(self):
        self.assertEqual(self.result(fixture(tail=bytes(19))),
                         {"section_sizes": [23, 31], "zero_padding": 19})

    def test_bad_checksum_and_truncation(self):
        bad = fixture()
        bad[-1] ^= 1
        with self.assertRaisesRegex(ValueError, "校验失败"):
            self.result(bad)
        with self.assertRaisesRegex(ValueError, "未正常结束"):
            self.result(fixture(truncate=True))

    def test_unused_and_mismatched_size(self):
        bad = fixture(extra=b"extra")
        struct.pack_into("<I", bad, 120, 32)
        with self.assertRaisesRegex(ValueError, "多出 5 字节.*声明不一致"):
            self.result(bad)

    def test_unknown_layout_and_nonzero_tail(self):
        for offset in (0, 4, 8, 16, 80, 88, 136, 144, 224, 228, 232):
            data = fixture()
            data[offset] ^= 255
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                self.result(data)
        with self.assertRaisesRegex(ValueError, "非零"):
            self.result(fixture(tail=b"unexpected"))

    def test_empty_directory_fails(self):
        self.assertFalse(next(facecheck.scan([self.root]))["ok"])

    def test_batch_read_only_and_exit_code(self):
        self.path.write_bytes(fixture())
        (self.root / "broken.iff").write_bytes(b"bad")
        (self.root / "unrelated.txt").write_bytes(b"ignore")
        before = {f.name: f.read_bytes() for f in self.root.iterdir()}
        args = [sys.executable, "-B", facecheck.__file__, "--json"]
        run = subprocess.run([*args, self.root], capture_output=True)
        self.assertEqual(run.returncode, 1)
        self.assertEqual([r["ok"] for r in json.loads(run.stdout)], [False, True])
        self.assertEqual(subprocess.run([*args, self.path], capture_output=True).returncode, 0)
        self.assertEqual(before, {f.name: f.read_bytes() for f in self.root.iterdir()})
