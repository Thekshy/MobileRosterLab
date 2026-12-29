"""Offline CSV roster editor for one Android v98 layout. Includes no game data."""
import argparse
import csv
import hashlib
import io
import json
import struct
import zlib
from pathlib import Path
from urllib.parse import urlsplit

SIZE, START, STRIDE, LIMIT = 5_278_816, 0x9F50, 576, 3414
OFFSET, COUNT = 460, 42
POSITIONS = ("PG", "SG", "SF", "PF", "C")
META = ["row", "player", "position", "overall_target"]
FIELDS = {f"attr_{i:02d}": i for i in range(COUNT)}
FIELDS.update(three_point=3, driving_dunk=13)
CREDIT_FIELDS = ["player", "kind", "creator", "url", "permission", "proof"]


def check(ok, message):
    if not ok:
        raise ValueError(message)


def digest(blob):
    return hashlib.sha256(blob).hexdigest()


def read_file(path, maximum):
    path = Path(path)
    check(path.is_file() and path.stat().st_size <= maximum, "expected a regular file within size limit")
    with path.open("rb") as stream:
        data = stream.read(maximum + 1)
    check(len(data) <= maximum, "file too large")
    return data


def table_bytes(path):
    return read_file(path, 4 * 1024 * 1024)


def load_csv(blob):
    table = csv.DictReader(io.StringIO(blob.decode("utf-8-sig"), newline=""), strict=True)
    names = table.fieldnames
    check(names and len(names) == len(set(names)), "empty CSV or duplicate column")
    rows = []
    for record in table:
        check(len(rows) < LIMIT, "too many rows")
        check(None not in record and None not in record.values(), "bad column count")
        check(all(not v.lstrip().startswith(("=", "+", "-", "@")) and
                  not any(ord(c) < 32 for c in v) for v in record.values()), "unsafe CSV cell")
        rows.append(record)
    check(rows, "empty CSV")
    return names, rows


def number(text, low, high, field):
    check(text.isascii() and text.isdecimal() and len(text) <= 4 and
          low <= int(text) <= high, f"invalid {field}, expected {low} to {high}")
    return int(text)


def parse_players(blob):
    columns, rows = load_csv(blob)
    check(columns[:4] == META and columns[-1] == "source", "invalid player headers")
    fields = columns[4:-1]
    check(fields and all(f in FIELDS for f in fields), "missing or unsupported attribute")
    check(len(set(FIELDS[f] for f in fields)) == len(fields), "duplicate attribute slot")
    seen = set()
    for row in rows:
        i = number(row["row"], 0, LIMIT - 1, "row")
        check(i not in seen, f"duplicate row {i}")
        seen.add(i)
        check(row["player"].strip() and row["source"].strip(), "missing player or source")
        check(row["position"] in POSITIONS, f"invalid position at {i}")
        for key in ["overall_target", *fields]:
            number(row[key], 25, 99, f"{key} at {i}")
        yield i, row, fields


def assets(path):
    columns, rows = load_csv(table_bytes(path))
    check(columns == CREDIT_FIELDS, "invalid asset headers")
    for r in rows:
        check(all(r[k].strip() for k in ("player", "kind", "creator")), "missing credit")
        check(r["permission"] in {"link-only", "original", "licensed"}, "bad permission")
        check(r["permission"] != "licensed" or r["proof"], "missing license proof")
        for link in [r["url"]] + ([r["proof"]] if r["proof"] else []):
            u = urlsplit(link)
            check(u.scheme == "https" and u.hostname and u.username is None and
                  not any(c.isspace() for c in link), "invalid HTTPS source or proof")
    return rows


def read_data(blob):
    if len(blob) == SIZE and blob[136:140] != b"ZLIB":
        return bytearray(blob), None
    check(152 <= len(blob) <= 2 * SIZE and blob[136:140] == b"ZLIB", "unsupported roster")
    for pos, fmt, expected in [(8, ">I", len(blob)), (64, "<I", SIZE), (88, "<I", len(blob)-136),
                               (140, ">I", SIZE), (144, ">I", len(blob)-136)]:
        check(struct.unpack_from(fmt, blob, pos)[0] == expected, "layout mismatch")
    reader = zlib.decompressobj()
    raw = reader.decompress(blob[152:], SIZE + 1)
    check(reader.eof and not reader.unused_data and len(raw) == SIZE, "bad length or stream")
    return bytearray(raw), bytearray(blob[:152])


def encode(raw, header):
    if header is None:
        return bytes(raw)
    out = header + zlib.compress(raw, 9)
    for pos, fmt, size in [(8, ">I", len(out)), (88, "<I", len(out)-136), (144, ">I", len(out)-136)]:
        struct.pack_into(fmt, out, pos, size)
    check(read_data(out)[0] == raw, "failed round trip")
    return bytes(out)


def label(raw, p):
    delta = struct.unpack_from("<i", raw, p)[0]
    start = p + delta - 1
    check(delta and 0 <= start <= SIZE - 2, "invalid string offset")
    end = next((i for i in range(start, min(start + 64, SIZE-1), 2) if raw[i:i+2] == b"\0\0"), None)
    check(end is not None, "unterminated label")
    return raw[start:end].decode("utf-16-le")


def inspect(raw, i):
    check(0 <= i < LIMIT, "invalid row")
    base = START + i * STRIDE
    name = (label(raw, base + 8) + " " + label(raw, base)).strip()
    pos = raw[base + 89] & 7
    check(name and pos < len(POSITIONS), f"invalid player record at {i}")
    values = raw[base + OFFSET:base + OFFSET + COUNT]
    check(all(v <= 222 and v % 3 == 0 for v in values), f"invalid attribute at {i}")
    return dict(row=i, player=name, position=POSITIONS[pos],
                attributes={f"attr_{n:02d}": 25 + v // 3 for n, v in enumerate(values)})


def change(blob, plan):
    raw, header = read_data(blob)
    edits = []
    for i, row, fields in parse_players(plan):
        existing = inspect(raw, i)
        for key in ("player", "position"):
            check(existing[key] == row[key], f"{key} mismatch at {i}")
        for key in fields:
            index = FIELDS[key]
            addr = START + i * STRIDE + OFFSET + index
            before, after = raw[addr], (int(row[key]) - 25) * 3
            if before != after:
                raw[addr] = after
                edits.append({"row": i, "player": row["player"], "field": key,
                              "from": 25 + before // 3, "to": 25 + after // 3})
    return (encode(raw, header) if edits else blob), edits


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="action", required=True)
    cmd = sub.add_parser("inspect", help="read selected row numbers as JSON")
    cmd.add_argument("source", type=Path)
    cmd.add_argument("rows", type=int, nargs="+")
    for op in ("check", "preview", "apply"):
        cmd = sub.add_parser(op)
        cmd.add_argument("players", type=Path)
        if op == "check":
            cmd.add_argument("assets", type=Path)
        else:
            cmd.add_argument("source", type=Path)
        if op == "apply":
            cmd.add_argument("out", type=Path)
            cmd.add_argument("--sha256", required=True, help="source_sha256 from preview")
            cmd.add_argument("--plan-sha256", help="plan_sha256 from preview")
    args = p.parse_args()
    if args.action == "check":
        count = len(list(parse_players(table_bytes(args.players))))
        refs = assets(args.assets)
        print(count, "players,", len(refs), "asset references. Review rights separately.")
        return
    check(args.source.suffix.lower() in (".dat", ".iff", ".bin"), "expected local roster file")
    raw = read_file(args.source, 2 * SIZE)
    sha = digest(raw)
    if args.action == "inspect":
        data, _ = read_data(raw)
        print(json.dumps(dict(source_sha256=sha, rows=[inspect(data, i) for i in args.rows]),
                         ensure_ascii=False, indent=2))
        return
    plan = table_bytes(args.players)
    if args.action == "apply":
        check(sha == args.sha256, "unexpected input SHA-256")
        if args.plan_sha256 is not None:
            check(digest(plan) == args.plan_sha256, "unexpected plan SHA-256")
        check(args.out.suffix == args.source.suffix, "output extension must match input")
    updated, edits = change(raw, plan)
    print(json.dumps(dict(source_sha256=sha, plan_sha256=digest(plan),
                          output_sha256=digest(updated), changes=edits), ensure_ascii=False, indent=2))
    if args.action == "apply":
        with args.out.open("xb") as f:
            f.write(updated)
        print("saved", args.out)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, zlib.error, struct.error, csv.Error) as error:
        raise SystemExit(str(error))
