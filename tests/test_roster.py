"""Use only synthetic, in-memory records. No game, phone, or network required."""
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

import roster as r

ROOT = Path(__file__).resolve().parents[1]
PLAN = (ROOT / "examples/players.csv").read_bytes()


def sample():
    raw = bytearray(r.SIZE)
    for i, surname, position in [(0, "Guard", 0), (1, "Center", 4)]:
        base = r.START + r.STRIDE * i
        for offset, text in [(0, surname), (8, "Demo")]:
            target = r.SIZE - 512 + i * 100 + (40 if offset else 0)
            struct.pack_into("<i", raw, base + offset, target - base - offset + 1)
            encoded = text.encode("utf-16-le")
            raw[target:target+len(encoded)] = encoded
        raw[base + 89] = position | 128
        raw[base + 460:base + 502] = bytes([150]) * 42
    return bytes(raw)


def wrap(blob):
    payload = zlib.compress(blob)
    header = bytearray(152)
    header[136:140] = b"ZLIB"
    struct.pack_into(">I", header, 8, 152 + len(payload))
    struct.pack_into("<I", header, 64, r.SIZE)
    struct.pack_into("<I", header, 88, 16 + len(payload))
    struct.pack_into(">II", header, 140, r.SIZE, 16 + len(payload))
    return bytes(header) + payload


class RosterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = sample()

    def test_long_surname(self):
        buf = bytearray(self.raw)
        loc = r.SIZE - 512
        val = "Example-Longsurname"
        buf[loc:loc+2*len(val)] = val.encode("utf-16-le")
        self.assertEqual(r.inspect(buf, 0)["player"], "Demo " + val)

    def test_only_selected_fields(self):
        after, changes = r.change(self.raw, PLAN)
        expected = bytearray(self.raw)
        for i, three, dunk in [(0, 84, 65), (1, 45, 85)]:
            base = r.START + r.STRIDE*i
            expected[base+463] = (three-25)*3
            expected[base+473] = (dunk-25)*3
        self.assertEqual(expected, after)
        self.assertEqual(len(changes), 4)

    def test_explicit_all_slots(self):
        plan = (ROOT / "examples/attributes.csv").read_bytes()
        after, changes = r.change(self.raw, plan)
        self.assertEqual(len(changes), 42)
        self.assertEqual(after[r.START+460:r.START+502], bytes(range(0, 126, 3)))
        self.assertEqual(after[r.START+502:], self.raw[r.START+502:])
        self.assertEqual(r.inspect(after, 0)["attributes"]["attr_41"], 66)

    def test_ovr_is_metadata(self):
        plain, _ = r.change(self.raw, PLAN)
        self.assertEqual(r.change(plain, PLAN.replace(b",82,", b",85,")), (plain, []))

    def test_wrap(self):
        actual, _ = r.change(wrap(self.raw), PLAN)
        self.assertEqual(r.read_data(actual)[0], r.change(self.raw, PLAN)[0])
        self.assertEqual(r.change(actual, PLAN), (actual, []))

    def test_bad_data(self):
        for broken in [b"", wrap(self.raw)[:-1], wrap(self.raw+b"x"), wrap(self.raw)+b"x"]:
            with self.assertRaises(ValueError):
                r.read_data(broken)
        for n in (r.START, r.START + 89, r.START + 460):
            blob = bytearray(self.raw)
            blob[n:n+4] = bytes([255])*4 if n != r.START else bytes(4)
            with self.assertRaises(ValueError):
                r.change(blob, PLAN)

    def test_fail_closed(self):
        for a, b in [(b"Demo Center", b"Other Name"), (b",PG,", b",PF,"),
                     (b",82,", b",100,"), (b",84,", b",,"),
                     (b",84,", b",24,"), (b",84,", b",9_0,"),
                     (b"1,Demo", b"0,Demo"), (b"0,Demo", b"3414,Demo"),
                     (b"driving_dunk", b"attr_03"), (b"driving_dunk", b"attr_42"),
                     (b"synthetic", b"=1+1"), (b"source", b"player")]:
            with self.subTest(b=b), self.assertRaises(ValueError):
                r.change(self.raw, PLAN.replace(a,b))

    def test_assets(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "refs.csv"
            p.write_bytes((ROOT / "examples/assets.csv").read_bytes())
            self.assertEqual(len(r.assets(p)), 1)
            p.write_bytes(p.read_bytes().replace(b"link-only", b"licensed"))
            with self.assertRaises(ValueError):
                r.assets(p)
            p.write_bytes(p.read_bytes().rstrip()+b"https://example.org/permission\n")
            self.assertEqual(len(r.assets(p)), 1)
            p.write_bytes(p.read_bytes().replace(b"https://", b"http://"))
            with self.assertRaises(ValueError):
                r.assets(p)

    def test_cli_preview_and_no_overwrite(self):
        def command(*args):
            return subprocess.run([sys.executable, "-B", str(ROOT / "roster.py"), *args],
                                  cwd=ROOT, capture_output=True, text=True)
        with tempfile.TemporaryDirectory() as tmp:
            src, dest = (Path(tmp)/n for n in ("initial.dat", "updated.dat"))
            src.write_bytes(self.raw)
            table = "examples/players.csv"
            self.assertEqual(json.loads(command("inspect", src, "0").stdout)["rows"][0]["player"], "Demo Guard")
            preview = json.loads(command("preview", table, src).stdout)
            self.assertEqual(set(Path(tmp).iterdir()), {src})
            args = ["apply", table, src, dest, "--sha256", preview["source_sha256"]]
            self.assertNotEqual(command(*args[:-1], "invalid").returncode, 0)
            self.assertNotEqual(command(*args, "--plan-sha256", "invalid").returncode, 0)
            self.assertFalse(dest.exists())
            ok = command(*args, "--plan-sha256", preview["plan_sha256"])
            self.assertEqual(ok.returncode, 0, ok.stderr)
            self.assertEqual(hashlib.sha256(dest.read_bytes()).hexdigest(), preview["output_sha256"])
            dest.write_bytes(b"keep")
            self.assertNotEqual(command(*args).returncode, 0)
            self.assertEqual(dest.read_bytes(), b"keep")
            self.assertEqual(src.read_bytes(), self.raw)


if __name__ == "__main__":
    unittest.main()
