"""Build reproducible, allowlisted archives for the optional Python CLI."""
import gzip
import hashlib
import io
from pathlib import Path
import tarfile

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "src" / "auto_maker" / "data"
SKILL = ("SKILL.md", "agents/openai.yaml") + tuple(
    f"references/{item}.md" for item in (
        "agent-lessons", "agent-six-layers", "definition-50", "engineering-execution",
        "hooks-reference", "mature-agent-teardown", "module-catalog", "module-map",
        "preset-format", "spec-template", "target-agent"
    )
)
DEMO = (
    "AGENTS.example.md", "ARCHITECTURE.md", "PRD.md", "SPEC.md", "cases.yaml",
    "cordis.patch.yml", "guard-config.json", "guard.js", "index.js", "package.json"
)


def sync(folder, items, target):
    buf = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=buf, mtime=0, compresslevel=9) as gz:
        with tarfile.open(fileobj=gz, mode="w") as tf:
            for relative in sorted(items):
                file = folder / relative
                if file.is_symlink() or folder.resolve() not in file.resolve().parents:
                    raise ValueError(file)
                content = file.read_text(encoding="utf-8").encode("utf-8")
                entry = tarfile.TarInfo(folder.name + "/" + relative)
                entry.size = len(content)
                tf.addfile(entry,io.BytesIO(content))
    payload = buf.getvalue()
    DATA.mkdir(parents=True, exist_ok=True)
    (DATA / target).write_bytes(payload)
    print(target, len(items), hashlib.sha256(payload).hexdigest())
