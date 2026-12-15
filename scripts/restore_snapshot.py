"""Rebuild the exact OpenHarness git tree from GitHub's pinned source archive."""
import argparse
import os
from pathlib import Path
import shutil
import sys
import tempfile
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"auto-maker/scripts"))
from snapshot import ARCHIVE, COMMIT, put, verify, safe

URL = f"https://codeload.github.com/HKUDS/OpenHarness/zip/{COMMIT}"


def restore(local=None):
    if ARCHIVE.exists() and not local:
        verify()
        return
    prefix=f"OpenHarness-{COMMIT}/"
    ARCHIVE.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ARCHIVE.parent) as tmp:
        stage=Path(tmp)
        if not local:
            local=stage/"download.zip"
            with urllib.request.urlopen(URL,timeout=120) as response, local.open("xb") as fp:
                shutil.copyfileobj(response,fp)
        out=stage/"source.zip"
        with zipfile.ZipFile(local) as src, zipfile.ZipFile(out,"w") as dest:
            for item in sorted(src.infolist(),key=lambda x:x.filename):
                if item.is_dir():
                    continue
                if not item.filename.startswith(prefix):
                    raise ValueError("unexpected upstream directory")
                name=safe(item.filename[len(prefix):])
                mode=item.external_attr>>16
                if mode & 0o170000 == 0o120000:
                    mode=0o120000
                else:
                    mode=0o100755 if mode&0o111 else 0o100644
                put(dest,name,mode,src.read(item))
        verify(out)
        os.replace(out,ARCHIVE)


if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("--archive",type=Path,help="local copy of "+URL)
    restore(ap.parse_args().archive)
    print(ARCHIVE)
