"""Read-only checks for mobile IFF files with two standard ZLIB sections."""
import argparse
import json
import struct
import zlib
from pathlib import Path

MAX_FILE = 64 * 1024 * 1024
MAX_STREAM = 64 * 1024 * 1024


def check_file(path):
    """Check one file without writing, extracting or modifying any contents."""
    if path.suffix.lower() != ".iff" or path.is_symlink() or not path.is_file():
        raise ValueError("请输入本地 .iff 普通文件")
    if path.stat().st_size > MAX_FILE:
        raise ValueError("文件超过 64 MiB 检查上限")
    with path.open("rb") as f:
        data = f.read(MAX_FILE + 1)
    if not 152 <= len(data) <= MAX_FILE or data[:4] != b"\x94\xef\x3b\xff":
        raise ValueError("文件大小或 IFF 标识不符合支持的格式")
    if struct.unpack_from(">I", data, 8)[0] != len(data):
        raise ValueError("文件总长度与头部记录不符")
    if struct.unpack_from("<I", data, 16)[0] != 2:
        raise ValueError("仅支持双段 ZLIB 布局")
    start = struct.unpack_from("<I", data, 4)[0]
    if not 152 <= start <= len(data) - 32:
        raise ValueError("首段偏移超出范围")

    errors, sizes = [], []
    for index, base in enumerate((64, 120), 1):
        expected, offset, packed = struct.unpack_from("<I12xI4xI", data, base)
        section = f"第 {index} 段"
        if offset != start or packed <= 16 or offset + packed > len(data):
            raise ValueError(f"{section} 长度或偏移异常")
        start = offset + packed
        marker, raw_size, stored_size = struct.unpack_from(">4sII", data, offset)
        if marker != b"ZLIB" or stored_size != packed:
            raise ValueError(f"{section} 标识或压缩长度不符")
        if not 0 < raw_size <= MAX_STREAM:
            raise ValueError(f"{section} 解压长度无效或超过 64 MiB")
        if raw_size != expected:
            errors.append(f"{section} 解压长度声明不一致 ({expected} / {raw_size})")
        reader = zlib.decompressobj()
        try:
            actual = len(reader.decompress(memoryview(data)[offset+16:start], raw_size + 1))
        except zlib.error:
            errors.append(f"{section} ZLIB 数据不完整或校验失败")
            continue
        if actual != raw_size or reader.unconsumed_tail:
            errors.append(f"{section} 实际解压长度不符")
        if not reader.eof:
            errors.append(f"{section} ZLIB 流未正常结束")
        if reader.unused_data:
            errors.append(f"{section} 压缩流后多出 {len(reader.unused_data)} 字节")
        sizes.append(actual)

    if start != len(data) and any(memoryview(data)[start:]):
        errors.append("末段之后有非零内容")
    if errors:
        raise ValueError("，".join(errors))
    return {"section_sizes": sizes, "zero_padding": len(data) - start}


def scan(paths):
    for path in paths:
        try:
            if path.is_dir() and not path.is_symlink():
                items = sorted(p for p in path.iterdir() if p.suffix.lower() == ".iff")
                if not items:
                    raise ValueError("目录内没有 .iff 文件")
            else:
                items = [path]
        except (ValueError, OSError) as error:
            yield {"file": str(path), "ok": False, "error": str(error)}
            continue
        for item in items:
            try:
                yield {"file": str(item), "ok": True, **check_file(item)}
            except (ValueError, OSError) as error:
                yield {"file": str(item), "ok": False, "error": str(error)}


def main():
    parser = argparse.ArgumentParser(description="只读检查两段 ZLIB 的安卓面补 IFF")
    parser.add_argument("paths", type=Path, nargs="+", help="文件或目录，不递归")
    parser.add_argument("--json", action="store_true", help="将结果作为 JSON 打印到终端")
    args = parser.parse_args()
    results = list(scan(args.paths))
    ok = sum(row["ok"] for row in results)
    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
    else:
        for row in results:
            if row["ok"]:
                summary = f"通过  解压字节数 {row['section_sizes']}  文件尾补零 {row['zero_padding']}"
            else:
                summary = f"未通过  {row['error']}"
            print(f"{row['file']}  {summary}")
        print(f"通过 {ok}/{len(results)}")
    return 0 if ok == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
