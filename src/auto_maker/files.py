"""Safe local publication for the optional legacy CLI."""
from __future__ import annotations

import hashlib
import shutil
import tarfile
import tempfile
import uuid
from pathlib import Path, PurePosixPath


def unpack(archive: Path, root: Path, name: str) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive, "r:gz") as tf:
        for member in tf:
            parts = PurePosixPath(member.name).parts
            if (not member.isfile() or len(parts) < 2 or parts[0] != name
                    or ".." in parts or "\\" in member.name or ":" in member.name):
                raise ValueError(f"归档目录或条目类型不合法 {member.name}")
            dest = root.joinpath(*parts)
            if root.resolve() not in dest.resolve().parents:
                raise ValueError("归档路径不在目标目录")
            dest.parent.mkdir(parents=True, exist_ok=True)
            with tf.extractfile(member) as src, dest.open("xb") as output:
                shutil.copyfileobj(src, output)
    return root / name


def hashes(root: Path) -> dict:
    result = {}
    for file in root.rglob("*"):
        if file.is_symlink():
            raise ValueError(f"拒绝链接 {file}")
        if file.is_file():
            result[file.relative_to(root)] = hashlib.sha256(file.read_bytes()).digest()
    return result


def backup(dest: Path) -> Path:
    if dest.is_symlink() or not dest.is_dir():
        raise ValueError(f"不是普通目录 {dest}")
    base = dest.parent.parent / ".auto-maker-legacy-history" / dest.parent.name
    base.mkdir(parents=True, exist_ok=True)
    path = base / (dest.name + "-" + uuid.uuid4().hex)
    dest.rename(path)
    return path


def publish(src: Path, dest: Path, force: bool):
    if dest.is_symlink() or (dest.exists() and not force):
        raise FileExistsError(f"已存在 {dest}")
    expected = hashes(src)
    if not expected:
        raise ValueError("没有可部署的文件")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        pending = Path(tmp) / "staging"
        shutil.copytree(src, pending)
        if hashes(pending) != expected:
            raise ValueError("暂存校验失败")
        previous = backup(dest) if dest.exists() else None
        try:
            pending.rename(dest)
        except OSError:
            if previous and not dest.exists():
                previous.rename(dest)
            raise
        return previous
