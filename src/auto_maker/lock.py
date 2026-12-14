"""preset.lock.json：冻结 SPEC 与产物的哈希，防止手改产物造成的漂移。

哈希前统一把 BOM 去掉、CRLF/CR 归一为 LF，保证 Windows 与 Linux 结果一致。
lock 自身、acceptance.* 与 SPEC.md 不参与 artifacts（SPEC 单独记 spec_sha256）。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any, List, Optional, Tuple

from . import __version__

LOCK_NAME = "preset.lock.json"
ARTIFACTS = (
    "package.json",
    "cordis.patch.yml",
    "index.js",
    "guard.js",
    "guard-config.json",
    "cases.yaml",
)
SPEC_VERSION_RE = re.compile(r"版本\s*/\s*日期[^：:\n]*[：:]\s*v?(\d+(?:\.\d+)*)")


def _normalize(path: Path) -> Optional[str]:
    """读取文本并归一化；不存在返回 None。"""
    if not path.is_file():
        return None
    text = path.read_bytes().decode("utf-8-sig", errors="replace")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def text_sha(path: Path) -> Optional[str]:
    text = _normalize(path)
    if text is None:
        return None
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _spec_info(preset_dir: Path, spec_path: Optional[Path]) -> Tuple[str, Optional[str]]:
    if spec_path is None:
        candidate = preset_dir / "SPEC.md"
        spec_path = candidate if candidate.is_file() else None
    if spec_path is None:
        return "", None
    text = _normalize(Path(spec_path)) or ""
    m = SPEC_VERSION_RE.search(text)
    return (m.group(1) if m else ""), hashlib.sha256(text.encode("utf-8")).hexdigest()


def _cases_summary(preset_dir: Path, cases: Optional[List[dict]]) -> Optional[dict]:
    path = preset_dir / "cases.yaml"
    sha = text_sha(path)
    if sha is None:
        return None
    cases = cases or []
    return {
        "count": len(cases),
        "tool": sum(1 for c in cases if (c.get("kind") or "tool") == "tool"),
        "hook": sum(1 for c in cases if c.get("kind") == "hook"),
        "sha256": sha,
    }


def build_lock(
    preset_dir: Path,
    spec_path: Optional[Path] = None,
    cases: Optional[List[dict]] = None,
) -> dict:
    preset_dir = Path(preset_dir).expanduser()
    spec_version, spec_sha = _spec_info(preset_dir, spec_path)
    artifacts = {}
    for name in ARTIFACTS:
        artifacts[name] = text_sha(preset_dir / name)  # None = 不存在
    return {
        "tool_version": __version__,
        "spec_version": spec_version,
        "spec_sha256": spec_sha,
        "artifacts": artifacts,
        "cases": _cases_summary(preset_dir, cases),
    }


def write_lock(preset_dir: Path, data: dict) -> Path:
    path = Path(preset_dir) / LOCK_NAME
    tmp = path.with_suffix(".tmp")
    # 显式 LF：保证 Windows 与 Linux 生成的 lock 逐字节一致（CI 会 git diff）
    text = json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    tmp.write_bytes(text.encode("utf-8"))
    os.replace(str(tmp), str(path))
    return path


def read_lock(preset_dir: Path) -> Optional[dict]:
    path = Path(preset_dir) / LOCK_NAME
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return {"__bad__": True}


def diff_lock(
    preset_dir: Path,
    spec_path: Optional[Path] = None,
    cases: Optional[List[dict]] = None,
) -> List[Tuple[str, str, str]]:
    """返回 [(level, code, message)]；level 为 error/warn。没有 lock 返回空。"""
    preset_dir = Path(preset_dir).expanduser()
    lock = read_lock(preset_dir)
    if lock is None:
        return []
    if lock.get("__bad__"):
        return [("error", "lock-bad-json", f"{LOCK_NAME} 不是合法 JSON；删掉后重跑 auto-maker run 重建")]

    findings: List[Tuple[str, str, str]] = []
    spec_version, spec_sha = _spec_info(preset_dir, spec_path)
    if lock.get("spec_version") != spec_version:
        findings.append(
            ("error", "lock-spec-version", f"SPEC 版本是 v{spec_version}，lock 记的是 v{lock.get('spec_version')} —— 改 SPEC 后必须升版本并重跑 run")
        )
    if lock.get("spec_sha256") != spec_sha:
        findings.append(
            ("error", "lock-spec-hash", "SPEC 内容与 lock 不一致 —— 改 SPEC 必须升版本，再重跑 run 重新生成产物")
        )

    expected = lock.get("artifacts") or {}
    for name in ARTIFACTS:
        actual = text_sha(preset_dir / name)
        if expected.get(name) != actual:
            state = "缺失" if actual is None else "已改动"
            findings.append(
                ("error", "lock-artifact", f"{name} {state}，与 lock 不一致 —— 不要手改产物；改 SPEC 后重跑 run")
            )

    cases_summary = _cases_summary(preset_dir, cases)
    if (lock.get("cases") or {}).get("sha256") != (cases_summary or {}).get("sha256"):
        findings.append(("error", "lock-cases", "cases.yaml 与 lock 不一致 —— 改用例后重跑 run 重建 lock"))

    if lock.get("tool_version") != __version__:
        findings.append(("warn", "lock-tool-version", f"lock 由 auto-maker {lock.get('tool_version')} 生成，当前是 {__version__}；重跑 run 可刷新"))
    return findings