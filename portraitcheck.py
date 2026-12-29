"""Read-only validation for one Android 98.0.2 portrait catalog layout."""
import argparse
import collections
import csv
import json
from pathlib import Path
import struct
import zlib


SLOTS = 2362
KEY_TABLE = 0x4A80
FILE_TABLE = 0x1BB90
STRIDE = 32
LIMIT = 16 * 1024 * 1024


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def section(stream, size, label):
    require(16 < size <= LIMIT, f"{label} 压缩长度越界")
    header = stream.read(16)
    require(len(header) == 16, f"{label} 段头不完整")
    magic, raw, stored, _ = struct.unpack(">4sIII", header)
    require(magic == b"ZLIB" and stored == size, f"{label} 标记或压缩长度不符")
    require(0 < raw <= LIMIT, f"{label} 解压长度越界")
    data = stream.read(size - 16)
    require(len(data) == size - 16, f"{label} 压缩数据不完整")
    reader = zlib.decompressobj()
    try:
        unpacked = reader.decompress(data, raw + 1)
    except zlib.error as exc:
        raise ValueError(f"{label} ZLIB 校验失败") from exc
    require(reader.eof and not reader.unused_data and not reader.unconsumed_tail
            and len(unpacked) == raw, f"{label} 压缩流边界或解压长度不符")
    return unpacked


def catalog(iff, cdf):
    for path in (iff, cdf):
        require(path.is_file() and not path.is_symlink(), "仅接受本地普通文件")
    extent = FILE_TABLE + SLOTS * STRIDE
    with iff.open("rb") as f:
        directory = f.read(extent)
    require(len(directory) == extent, "IFF 目录不完整")
    keys = set()
    with cdf.open("rb") as f:
        for slot in range(SLOTS):
            key = struct.unpack_from("<I", directory, KEY_TABLE + STRIDE * slot)[0]
            require(key not in keys, f"槽位 {slot} 目录键重复")
            keys.add(key)
            a, sa, b, sb = struct.unpack_from("<4Q", directory, FILE_TABLE + STRIDE * slot)
            require(a == f.tell() and b == a + sa, f"槽位 {slot} 的 CDF 偏移不连续")
            metadata = section(f, sa, f"槽位 {slot} 元数据")
            require(len(metadata) >= 4 and int.from_bytes(metadata[:4], "little") == key,
                    f"槽位 {slot} 的元数据键与目录不符")
            section(f, sb, f"槽位 {slot} 贴图")
        require(not f.read(1), "CDF 末尾有未登记的数据")
    return keys


def compare_csv(path, keys):
    require(path.is_file() and not path.is_symlink() and path.stat().st_size <= 4 * 1024**2,
            "CSV 应为不超过 4 MiB 的本地文件")
    rows = collections.defaultdict(list)
    with path.open(encoding="utf-8-sig", newline="") as f:
        table = csv.DictReader(f, strict=True)
        names = table.fieldnames or []
        require("portrait_id" in names and len(set(names)) == len(names),
                "需要唯一的 portrait_id 列且列名不能重复")
        for row in table:
            text = row["portrait_id"]
            require(None not in row and None not in row.values() and text.isascii()
                    and text.isdecimal() and len(text) <= 5 and int(text) <= 65535,
                    f"CSV 第 {table.line_num} 行列数或头像编号有误")
            rows[int(text)].append(table.line_num)
    require(rows, "CSV 没有数据行")
    missing = {i: lines for i, lines in rows.items() if zlib.crc32(f"{i:04d}".encode("ascii")) not in keys}
    shared = {i: lines for i, lines in rows.items() if len(lines) > 1}
    return dict(rows=sum(map(len, rows.values())), unique_ids=len(rows),
                missing=missing, shared=shared)


def main():
    p = argparse.ArgumentParser(description="只读检查安卓 98.0.2 的头像目录及压缩流")
    p.add_argument("iff", type=Path)
    p.add_argument("cdf", type=Path)
    p.add_argument("--csv", type=Path, help="可选的 portrait_id 表格")
    args = p.parse_args()
    try:
        keys = catalog(args.iff, args.cdf)
        report = dict(catalog_ok=True, slots=len(keys), streams=2 * len(keys))
        if args.csv:
            report.update(compare_csv(args.csv, keys))
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return int(bool(report.get("missing")))
    except (OSError, ValueError, csv.Error, struct.error) as error:
        print(json.dumps(dict(error=str(error)), ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
