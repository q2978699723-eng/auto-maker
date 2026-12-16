"""Build the Codex distribution using an explicit list. Run from any folder."""
import csv
import io
import importlib.util
import hashlib
import json
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ("assets/receipts.py", "scripts/harness.py", "scripts/check_harness.py", "scripts/scenarios.py",
           "SKILL.md", "agents/openai.yaml", "assets/install.ps1",
           "references/build.md", "references/decisions.md", "scripts/Build-Skill.ps1",
           "references/questions.json",
           "scripts/entry_checks.py", "scripts/probe_runtime.py", "scripts/audit_session.py",
           "scripts/acceptance.py", "scripts/inputs.py", "scripts/distribution.py",
           "scripts/project.py", "scripts/snapshot.py", "references/full-project.md",
           "references/host-map.tsv", "assets/chat/chat.py", "references/chat.md", "assets/openharness-0.1.9.zip")
DOCS = ("新主机快速安装指南.md", "LICENSE")


def build(out):
    folder = ROOT / "auto-maker"
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location("snapshot", folder/"scripts/snapshot.py")
    snapshot = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(snapshot)
    index = snapshot.verify()
    files = {}
    for name in RUNTIME:
        path = folder / name
        if path.is_symlink() or folder.resolve() not in path.resolve().parents:
            raise ValueError(name)
        files[name] = path.read_bytes()
    rows = list(csv.reader(io.StringIO(files["references/host-map.tsv"].decode()), delimiter="\t"))[1:]
    if [row[0] for row in rows] != [f"P{i:02}" for i in range(1, 51)] or any(
            name not in index for row in rows for name in row[1].split()):
        raise ValueError("工程索引不完整")
    version = re.search(r'(?m)^  version: "(\d+\.\d+\.\d+)"', files["SKILL.md"].decode()).group(1)
    manifest = dict(name=folder.name, version=version, files={
        name: hashlib.sha256(data).hexdigest().upper() for name, data in files.items()
    })
    (ROOT / "install.ps1").write_bytes(files["assets/install.ps1"])
    (ROOT / "manifest.json").write_bytes((json.dumps(manifest, indent=2) + "\n").encode())
    out.mkdir(parents=True, exist_ok=True)
    package = out / ("auto-maker-" + version + ".zip")
    entries = {name: (ROOT / name).read_bytes() for name in ("install.ps1", "manifest.json", *DOCS)}
    entries.update({"auto-maker/" + key: value for key, value in files.items()})
    survey = io.StringIO(newline="")
    writer = csv.writer(survey)
    writer.writerow(["编号", "业务问题", "业务答案", "验收预期"])
    for pid, prompt in json.loads(files["references/questions.json"]).items():
        writer.writerow([pid, prompt, "", ""])
    entries["50项产品定义.csv"] = survey.getvalue().encode("utf-8-sig")
    staging = package.with_suffix(".zip.tmp")
    with zipfile.ZipFile(staging, "w") as z:
        for name, data in sorted(entries.items()):
            item = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            item.create_system = 3
            item.external_attr = 0o100644 << 16
            z.writestr(item, data, compress_type=zipfile.ZIP_STORED if name.endswith(".zip") else zipfile.ZIP_DEFLATED)
    with zipfile.ZipFile(staging) as z:
        if z.testzip() or any(z.read(k) != v for k, v in entries.items()):
            raise ValueError("ZIP 自检失败")
    staging.replace(package)
    digest = hashlib.sha256(package.read_bytes()).hexdigest().upper()
    package.with_suffix(".zip.sha256").write_bytes(f"{digest}  {package.name}\n".encode())
    print(package.name, digest)


if __name__ == "__main__":
    build(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "dist")
