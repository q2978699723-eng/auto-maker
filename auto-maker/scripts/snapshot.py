"""Validate and materialize every Git blob, preserving the upstream executable bit."""
from __future__ import annotations

import hashlib
import os
import re
import stat
import zipfile
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / "assets/openharness-0.1.9.zip"
COMMIT = "a0f8552c69d6d0b25d613af288823212a8b6b59a"
TREE = "79cb3b98d94bbd52f6b8b88fdbb3c04957871bf9"
COUNT = 452
SIZE = 12142014


def require(test, message):
    if not test:
        raise ValueError(message)


def safe(name):
    parts = name.split("/")
    require(not re.search(r'[\x00-\x1f\\:*?"<>|]', name)
            and all(part and not part.endswith((".", " ")) and part.lower() != ".git"
                    and not re.fullmatch(r"(con|aux|prn|nul|com[0-9]|lpt[0-9])(\..*)?", part, re.I)
                    for part in parts), f"不支持的相对路径 {name}")
    return name


def plain(path):
    st = path.lstat()
    require(not stat.S_ISLNK(st.st_mode) and not (getattr(st, "st_file_attributes", 0) & 1024),
            f"拒绝链接或联接 {path}")
    return st


def member(root, name):
    """Reject links in any component, including directory junctions on Windows."""
    path = root
    for part in safe(name).split("/"):
        path = path / part
        st = plain(path)
    require(stat.S_ISREG(st.st_mode), f"要求普通文件 {path}")
    return path


def oid(data, kind="blob"):
    return hashlib.sha1(f"{kind} {len(data)}\0".encode() + data).hexdigest()


def tree_id(index):
    groups = defaultdict(list)
    for name, (mode, digest) in index.items():
        parent, _, leaf = name.rpartition("/")
        groups[parent].append((leaf, mode, digest))
        while parent:
            parent = parent.rpartition("/")[0]
            groups.setdefault(parent, [])
    for folder in sorted(groups, key=len, reverse=True):
        content = b"".join(f"{mode:o} {leaf.rstrip('/')}\0".encode() + bytes.fromhex(value)
                           for leaf, mode, value in sorted(groups[folder]))
        digest = oid(content, "tree")
        if not folder:
            return digest
        parent, _, leaf = folder.rpartition("/")
        groups[parent].append((leaf + "/", 0o40000, digest))


def verify(archive=ARCHIVE, target=None):
    """target, if supplied, must be a new directory in a private staging area."""
    if target is not None:
        target.mkdir()
    with zipfile.ZipFile(archive) as z:
        entries = z.infolist()
        require(len(entries) == COUNT and sum(i.file_size for i in entries) == SIZE,
                "源码包文件数量或体积错误，请重新解压可信发布包")
        index = {}
        seen = set()
        for item in entries:
            name = safe(item.filename)
            mode = item.external_attr >> 16
            require((mode in (0o100644, 0o100755) or (mode == 0o120000 and name == ".agents/skills")) and name.casefold() not in seen, name)
            seen.add(name.casefold())
            data = z.read(item)
            index[name] = (mode, oid(data))
            if target is not None:
                file = target / name
                file.parent.mkdir(exist_ok=True, parents=True)
                with file.open("xb") as fp:
                    fp.write(data)
                if os.name != "nt":
                    file.chmod(0o644 if mode==0o120000 else mode & 0o777)
        require(tree_id(index) == TREE, "源码内容、路径或执行权限与 OpenHarness v0.1.9 不符")
        return index


def put(z, name, mode, data):
    info = zipfile.ZipInfo(name, (2026, 12, 12, 0, 0, 0))
    info.create_system = 3
    info.external_attr = mode << 16
    z.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED)
