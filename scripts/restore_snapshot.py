"""Rebuild the offline snapshot from an official shallow Git clone. Requires Python 3.10+."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "auto-maker/scripts"))
from snapshot import ARCHIVE, COMMIT, TREE, COUNT, verify


def restore():
    if ARCHIVE.exists():
        verify()
        return
    upstream = "https://github.com/NousResearch/hermes-agent.git"
    ARCHIVE.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=ARCHIVE.parent) as tmp:
        stage = Path(tmp)
        repo = stage / "repo.git"
        subprocess.run(["git", "clone", "--bare", "--depth=1", "--branch", "v1.0.3", upstream, repo], check=True)
        def git(*args):
            return subprocess.check_output(["git", "-C", repo, *args])
        if git("rev-parse", "HEAD", "HEAD^{tree}").decode().splitlines() != [COMMIT, TREE]:
            raise ValueError("upstream tag changed")
        entries = []
        for line in git("ls-tree", "-r", "-z", COMMIT).split(b"\0"):
            if line:
                meta, name = line.split(b"\t", 1)
                mode, kind, oid = meta.split()
                if kind != b"blob":
                    raise ValueError(name)
                entries.append((oid, int(mode, 8), name.decode("utf-8")))
        if len(entries) != COUNT:
            raise ValueError("unexpected file count")
        with tempfile.TemporaryFile() as ids, zipfile.ZipFile(stage/"archive.zip", "w") as archive:
            ids.writelines(oid+b"\n" for oid, _, _ in entries)
            ids.seek(0)
            with subprocess.Popen(["git", "-C", repo, "cat-file", "--batch"], stdin=ids, stdout=subprocess.PIPE) as proc:
                for oid, mode, name in entries:
                    actual, kind, size = proc.stdout.readline().split()
                    if actual != oid or kind != b"blob":
                        raise ValueError(name)
                    data = proc.stdout.read(int(size))
                    if proc.stdout.read(1) != b"\n":
                        raise ValueError(name)
                    info = zipfile.ZipInfo(name, date_time=(2026,12,12,0,0,0))
                    info.create_system = 3
                    info.external_attr = mode << 16
                    archive.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=6)
                if proc.wait() != 0:
                    raise RuntimeError("git cat-file failed")
        verify(stage/"archive.zip")
        os.replace(stage/"archive.zip", ARCHIVE)


if __name__ == "__main__":
    restore()
