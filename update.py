"""Build a private updated main OBB from a supported local copy. Offline, no extraction of other files."""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import os
from pathlib import Path
import shutil
import struct
import sys
import tempfile
import zipfile
import zlib

import trade

PACKAGE = "com.t2ksports.nba2k20and"
FILENAME = f"main.98.{PACKAGE}.obb"
MEMBER = f"Android/obb/{PACKAGE}/{FILENAME}"
BLOCK = 2048
HEADER = 44 * BLOCK
CHUNK = 4 * 1024 * 1024
ROSTER = zlib.crc32(b"ROSTER.IFF")

# Both the input and output must match a complete, tested build.
BUILDS = {
    "base525": (2026366976,
                "85d39a83b70dbe2a7484cd55981b760ba410cfd05bff688ea479fed28cbb979c",
                "9ba7d6fd0a2b972c95197c7611a9d399681883521fa47f5d5fa5a4fcc273ddf4"),
    "r7": (2036076544,
           "3727d56ce3f590a7c1a4440d9a1497d844f41a5c4be9323e309f2fa3acc90119",
           "aed2f5d2eec8143df283bbc1cd49e4938c2995063bcb63aeeaff2b50cbc4ea33"),
    "r8": (2102493184,
           "3fbd96f161f250acc9f513d8d4f41c7c4cfabd575f2cca2f5a1972f8ef0d80dd",
           "447d80561a1b06eb1f81deede20d416c4cd8c8942207d3697250b7c84ed2750d"),
    "r9": (2111639552,
           "2cbaba8c51dda552d537fef7b6ed3347d38f11bed5ebb9b224b9318b88b79f39",
           "30c6796c231324601a460465a94a9406f67ce676bb4e2586dedfd7e346187942"),
}


def require(test, message):
    if not test:
        raise ValueError(message)


def digest(stream):
    sha = hashlib.sha256()
    for part in iter(lambda: stream.read(CHUNK), b""):
        sha.update(part)
    return sha.hexdigest()


@contextlib.contextmanager
def source(path):
    require(path.is_file(), "找不到输入文件。")
    if path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as archive:
            items = [i for i in archive.infolist() if i.filename == MEMBER]
            require(len(items) == 1, "ZIP 中缺少对应主文件或有重名项。")
            info = items[0]
            require(info.compress_type == zipfile.ZIP_STORED and not info.flag_bits & 1,
                    "请选择未加密的兼容迁移包，或先解压再选择主 OBB。")
            with archive.open(info) as data:
                yield data, info.file_size
    else:
        require(path.suffix.lower() == ".obb", "请选择主 OBB 或包含主数据的 ZIP。")
        with path.open("rb") as data:
            yield data, path.stat().st_size


def identify(stream, size):
    matches = [(name, old, new) for name, (n, old, new) in BUILDS.items() if size == n]
    why = "主文件不匹配。仅支持指定的 525 人版本，不能直接用于原版、补充包或未知改版。"
    require(matches, why)
    actual = digest(stream)
    for name, old, new in matches:
        if actual in (old, new):
            return name, actual == new
    raise ValueError(why)


def locate(header, size):
    require(len(header) == HEADER, "主索引不完整。")
    count = struct.unpack_from("<I", header, 24)[0]
    require(0 < count <= (HEADER - 248) // 16, "主索引项数异常。")
    require(struct.unpack_from("<I", header, 40)[0] * BLOCK == size, "主文件长度异常。")
    rows = [(i, *struct.unpack_from("<4I", header, i)) for i in range(248, 248 + 16 * count, 16)]
    slots = [r for r in rows if r[3] == ROSTER]
    require(len(slots) == 1, "无法唯一定位名单。")
    index, length, reserved, _, start = slots[0]
    end = min((r[4] for r in rows if r[4] > start), default=size // BLOCK)
    capacity = (end - start) * BLOCK
    require(reserved == 0 and HEADER <= start * BLOCK < end * BLOCK <= size
            and 152 < length <= capacity <= 2 * 1024**2, "名单边界异常。")
    return index, start * BLOCK, length, capacity


def repack(buf, length, label):
    require(len(buf) >= length > 152 and buf[136:140] == b"ZLIB" and not any(buf[length:]),
            "名单区段或结尾填充异常。")
    for fmt, offset, expected in ((">I", 8, length), ("<I", 64, trade.RAW_SIZE),
                                  ("<I", 88, length - 136), (">I", 140, trade.RAW_SIZE),
                                  (">I", 144, length - 136)):
        require(struct.unpack_from(fmt, buf, offset)[0] == expected, "名单长度记录不一致。")
    decoder = zlib.decompressobj()
    raw = decoder.decompress(buf[152:length], trade.RAW_SIZE + 1)
    require(decoder.eof and not decoder.unused_data and len(raw) == trade.RAW_SIZE,
            "压缩流长度异常。")
    require(trade.BASES.get(hashlib.sha256(raw).hexdigest()) == label, "主文件与名单版本不一致。")
    changed = trade.apply(raw)
    compressed = zlib.compress(changed, 9)
    total = 152 + len(compressed)
    require(total <= len(buf), "压缩结果超出本版可用空间，请使用标准 zlib。")
    header = bytearray(buf[:152])
    for fmt, offset, value in ((">I", 8, total), ("<I", 88, total - 136), (">I", 144, total - 136)):
        struct.pack_into(fmt, header, offset, value)
    return total, (header + compressed).ljust(len(buf), b"\0")


def write_copy(stream, target, size, label):
    stream.seek(0)
    header = bytearray(stream.read(HEADER))
    index, start, length, capacity = locate(header, size)
    stream.seek(start)
    buf = stream.read(capacity)
    require(len(buf) == capacity, "源文件被截断。")
    total, new_block = repack(buf, length, label)
    struct.pack_into("<I", header, index, total)
    stream.seek(HEADER)
    target.parent.mkdir(parents=True, exist_ok=True)
    require(shutil.disk_usage(target.parent).free >= size + 32 * 1024**2, "输出位置至少需 2.1 GB 可用空间。")
    require(not target.exists() and not target.is_symlink(), "目标已存在。请保留原文件并另选输出目录。")
    # Publish an already verified, complete file without replacing an existing one.
    out = tempfile.NamedTemporaryFile(dir=target.parent, prefix=".roster-", suffix=".part", delete=False)
    pending_path = Path(out.name)
    try:
        with out:
            out.write(header)
            pending = start - HEADER
            while pending:
                data = stream.read(min(CHUNK, pending))
                require(data, "源文件读取中断。")
                out.write(data)
                pending -= len(data)
            stream.seek(start + capacity)
            out.write(new_block)
            shutil.copyfileobj(stream, out, CHUNK)
            out.flush()
            os.fsync(out.fileno())
        with pending_path.open("rb") as result:
            require(pending_path.stat().st_size == size and digest(result) == BUILDS[label][2],
                    "结果与参考文件不一致。请检查文件和 Python 的 zlib 版本。")
        if os.name == "nt":
            # On Windows rename() refuses an existing target.
            pending_path.rename(target)
        else:
            try:
                os.link(pending_path, target)
            except FileExistsError:
                raise
            except OSError as exc:
                raise ValueError("无法安全另存到这个目录。请用 --output 指定电脑本地磁盘目录。") from exc
    finally:
        pending_path.unlink(missing_ok=True)


def update(path, folder=None, check=False):
    target = (folder or path.parent / "r10") / FILENAME
    print("正在校验本地文件…", flush=True)
    with source(path) as (stream, size):
        label, current = identify(stream, size)
        if current:
            print(f"{label} 已应用 r10 交易。没有写入文件。")
            return None
        if check:
            print(f"识别到 {label}，可应用 r10 交易。没有写入文件。")
            return None
        print(f"已识别 {label}，正在另存和复核主文件…", flush=True)
        write_copy(stream, target, size, label)
    print("SHA-256", BUILDS[label][2])
    print("输出文件", target.resolve())
    print("已保留输入文件。游戏完全退出后，请备份原主文件，再按说明替换。保留配套的补充包。")
    return target


def choose_file():
    try:
        import tkinter as tk
        from tkinter import filedialog
    except ImportError as err:
        raise ValueError("没有可用的文件选择窗口，请在命令行指定文件。") from err
    try:
        root = tk.Tk()
        root.withdraw()
        try:
            return filedialog.askopenfilename(title="选择本地的主 OBB 或 r9 ZIP")
        finally:
            root.destroy()
    except (RuntimeError, tk.TclError) as err:
        raise ValueError("无法启动图形窗口，请在命令行指定文件。") from err


def main():
    parser = argparse.ArgumentParser(description="在本地应用 r10 交易，另存主文件并核验。")
    parser.add_argument("input", nargs="?", help="本地主 OBB 或 ZIP 路径")
    parser.add_argument("--output", type=Path, help="输出目录，默认在输入文件旁新建 r10")
    parser.add_argument("--check", action="store_true", help="仅检查输入是否支持，不写文件")
    args = parser.parse_args()
    try:
        selected = args.input or choose_file()
        if selected:
            update(Path(selected).expanduser(), args.output, args.check)
    except (ValueError, OSError, RuntimeError, EOFError, struct.error, zipfile.BadZipFile, zlib.error) as err:
        parser.exit(1, f"更新停止。{err}\n")


if __name__ == "__main__":
    main()
