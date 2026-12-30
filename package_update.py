"""Build a deterministic source-only release ZIP. Never scan a user's input directory."""
from hashlib import sha256
from pathlib import Path
import stat
import zipfile

ROOT = Path(__file__).resolve().parent
NAME = "MobileRosterLab-Update"
FILES = ("LICENSE", "docs/trades.md", "trade.py", "update.py", "交易更新.cmd", "交易更新.command")


def package(source, destination):
    contents = {}
    for name in FILES:
        f = source / name
        if f.resolve() != source.resolve() / name or not f.is_file() or f.stat().st_size > 256 * 1024:
            raise ValueError(f"发布源文件不符合预期，已停止 {name}")
        data = f.read_bytes().decode("utf-8").replace("\r\n", "\n")
        if "\0" in data:
            raise ValueError(f"源文件包含二进制数据 {name}")
        if name.endswith(".cmd"):
            data = data.replace("\n", "\r\n")
        contents[f"{NAME}/{name}"] = data.encode("utf-8")
    with zipfile.ZipFile(destination, "x") as archive:
        for member, data in contents.items():
            info = zipfile.ZipInfo(member)
            info.create_system = 3
            mode = 0o755 if member.endswith(".command") else 0o644
            info.external_attr = (stat.S_IFREG | mode) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, data)
    with zipfile.ZipFile(destination) as archive:
        if archive.namelist() != list(contents) or any(archive.read(k) != v for k, v in contents.items()):
            raise ValueError("发布文件校验失败")
    return sha256(destination.read_bytes()).hexdigest()


if __name__ == "__main__":
    output = Path.cwd() / (NAME + ".zip")
    print(package(ROOT, output), output)
