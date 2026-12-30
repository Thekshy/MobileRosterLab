"""Synthetic roster fixtures only. No game files or external dependencies."""

from hashlib import sha256
import struct
import unittest
from unittest.mock import patch

import trade


def player(index):
    return 0x9F50 + 576*index


def team(index):
    return 0x2080E0 + 1272*index


def link(data, at, target):
    struct.pack_into("<iI", data, at, target-at+1 if target else 0, 0)


def synthetic(updated=False):
    """Generate unrelated player IDs around the six slots used by this scenario."""
    data = bytearray(trade.RAW_SIZE)
    pool = iter(range(1500, 2025))
    squads = [[next(pool) for _ in range(17 + (t >= 15))] for t in range(30)]
    west, east = squads[-2:]
    west[4], west[9], west[15] = 422, 228, 913
    east[3], east[16], east[17] = 197, 1148, 1169
    numbers = {row: 50+j for squad in squads for j, row in enumerate(squad)}
    numbers.update({422: 23, 197: 23, 228: 7, 913: 4,
                    east[8]: 7, east[9]: 4, east[10]: 0, east[11]: 0})
    free = list(range(2100, 2266))
    if updated:
        # Construct expected final lists independently of the implementation.
        squads[28] = west[:4] + [197] + west[5:9] + west[10:15] + west[16:]
        squads[29] = east[:3] + [422, east[4], 228, 913] + east[5:16]
        free.extend([1148, 1169])
        numbers.update({228: 6, 913: 40})
    for row, no in numbers.items():
        start = player(row)
        # Sentinels for adjacent packed fields, model, portrait and ability bytes.
        struct.pack_into("<H", data, start+49, 0xB01B | (no << 5))
        for field in (44, 98, 402):
            struct.pack_into("<H", data, start+field, row+field)
        data[start+460:start+502] = bytes(range(42))
    for t, rows in enumerate(squads):
        base = team(t)
        data[base+225] = len(rows)
        for j, i in enumerate(rows):
            for offset, n in [(0,18), (280,16), (416,10)] + [(496+40*k,5) for k in range(5)]:
                if j < n:
                    link(data, base+offset+8*j, player(i))
            for offset in (32, 376):
                link(data, player(i)+offset, base)
    start = 0x204590
    link(data, 0x78, start)
    link(data, 0x88, start+8008)
    for j, row in enumerate(free):
        link(data, start+8*j, player(row))
    struct.pack_into("<I", data, start+8000, len(free))
    return bytes(data)


class TradeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before = synthetic()
        cls.after = synthetic(updated=True)

    def test_apply_and_repeat(self):
        source = sha256(self.before).hexdigest()
        target = sha256(self.after).hexdigest()
        with patch.dict(trade.BASES, {source: "synthetic"}), patch.dict(trade.TARGETS, {source: target}):
            result = trade.apply(self.before)
            self.assertTrue(result == self.after, "unexpected changes outside the synthetic transaction")
            self.assertIs(trade.apply(result), result)
            self.assertEqual(sha256(self.before).hexdigest(), source)

    def test_unknown_or_wrong_length(self):
        for raw in (self.before, self.after, b"", self.before[:-1]):
            with self.assertRaises(ValueError):
                trade.apply(raw)

    def test_reject_unexpected_output(self):
        source = sha256(self.before).hexdigest()
        with patch.dict(trade.BASES, {source: "synthetic"}), patch.dict(trade.TARGETS, {source: "0"*64}):
            with self.assertRaisesRegex(ValueError, "摘要"):
                trade.apply(self.before)

    def test_structural_validation(self):
        for label, offset in (
            ("team size", team(29)+225), ("reserve", team(0)+17*8),
            ("lineup", team(28)+656), ("reverse link", player(422)+376),
            ("upper word", player(197)+36), ("pool count", 0x204590+8000),
            ("pool bounds", 0x78), ("pool tail", 0x204590+166*8),
        ):
            with self.subTest(field=label):
                buf = bytearray(self.before)
                buf[offset] ^= 1
                with self.assertRaises(ValueError):
                    trade._trade(bytes(buf))

    def test_duplicate_free_agent(self):
        buf = bytearray(self.before)
        link(buf, 0x204590+8, player(2100))
        with self.assertRaisesRegex(ValueError, "自由球员"):
            trade._trade(bytes(buf))

    def test_new_number_collision(self):
        buf = bytearray(self.before)
        start = team(29)
        first = start + struct.unpack_from("<i", buf, start)[0] - 1
        struct.pack_into("<H", buf, first+49, 6 << 5)
        with self.assertRaisesRegex(ValueError, "号码冲突"):
            trade._trade(bytes(buf))


if __name__ == "__main__":
    unittest.main()
