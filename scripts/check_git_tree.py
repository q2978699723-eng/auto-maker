"""Verify a OpenHarness v0.1.9 ZIP independently with Git's own tree writer, without a checkout."""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
import zipfile

EXPECTED = "79cb3b98d94bbd52f6b8b88fdbb3c04957871bf9"


def verify(archive, manifest=None):
    records = []
    seen = set()
    with zipfile.ZipFile(archive) as src:
        for item in src.infolist():
            name = item.filename
            parts = name.split("/")
            if (name.casefold() in seen or any(p in ("", ".", "..", ".git") for p in parts)
                    or any(c in name for c in "\t\n\r\\\0")):
                raise ValueError(name)
            seen.add(name.casefold())
            mode = item.external_attr >> 16
            if mode not in (0o100644, 0o100755) and (mode,name)!=(0o120000,".agents/skills"):
                raise ValueError(name)
            data = src.read(item)
            sha = hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()
            records.append(f"{mode:o} {sha}\t{name}")
    with tempfile.TemporaryDirectory() as temp:
        env = {k:v for k,v in os.environ.items() if not k.upper().startswith("GIT_")}
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        def git(*args, data=None):
            return subprocess.check_output(["git", *args], input=data, cwd=temp, env=env).decode().strip()
        git("init", "-q", "--bare", "--object-format=sha1")
        git("update-index", "-z", "--index-info", data=("\0".join(records)+"\0").encode())
        tree = git("write-tree", "--missing-ok")
    if tree != EXPECTED or len(records) != 452:
        raise ValueError(f"unexpected Git tree {tree}, {len(records)} files")
    if manifest:
        with manifest.open("x", encoding="utf-8", newline="\n") as fp:
            fp.write("\n".join(records)+"\n")
    print(f"Git tree {tree} · {len(records)} files")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("archive", type=Path)
    ap.add_argument("--manifest", type=Path)
    args = ap.parse_args()
    verify(args.archive, args.manifest)
