"""Shared install logic: detect agent homes, unpack, copy, verify."""

from __future__ import annotations

import os
import yaml
from .files import backup, publish, unpack
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

# Agent key -> (display name, home env var, default home dir, extra hint)
TARGETS: Dict[str, dict] = {
    "dsh": {
        "label": "DeepSeek Harness",
        "env": "DSH_HOME",
        "home": "~/.dsh",
        "hint": "重启 dsh web，或新开会话即可在 skill 目录看到",
    },
    "workbuddy": {
        "label": "WorkBuddy",
        "env": "WORKBUDDY_HOME",
        "home": "~/.workbuddy",
        "hint": "在 WorkBuddy 里刷新/重开技能列表（设置 → 技能）",
    },
    "codex": {
        "label": "Codex",
        "env": None,
        "home": "~/.agents",
        "hint": "重启 codex 会话",
    },
    "claude": {
        "label": "Claude Code",
        "env": None,
        "home": "~/.claude",
        "hint": "重启 claude 会话",
    },
}

SKILL_NAME = "dsh-agent-builder"


@dataclass
class Target:
    key: str
    label: str
    home: Path
    skills_dir: Path
    exists: bool
    hint: str


def resolve_target(key: str) -> Target:
    meta = TARGETS[key]
    env = meta["env"]
    raw = os.environ.get(env) if env else None
    home = Path(os.path.expanduser(raw or meta["home"]))
    return Target(
        key=key,
        label=meta["label"],
        home=home,
        skills_dir=home / "skills",
        exists=home.is_dir(),
        hint=meta["hint"],
    )


def detect_targets() -> List[Target]:
    """Every known agent whose home directory exists on this machine."""
    return [t for t in (resolve_target(k) for k in TARGETS) if t.exists]


def pick_targets(requested: str) -> List[Target]:
    if requested == "all":
        return [resolve_target(k) for k in TARGETS]
    if requested == "auto":
        found = detect_targets()
        if not found:
            raise SystemExit(
                "没有检测到任何 agent 目录（~/.dsh、~/.workbuddy、~/.agents、~/.claude）。\n"
                "请用 --target 指定，例如 --target workbuddy，或用 --path 指定目录。"
            )
        return found
    if requested not in TARGETS:
        raise SystemExit(f"未知 target: {requested}，可选：auto / all / {' / '.join(TARGETS)}")
    return [resolve_target(requested)]


def bundled_archive() -> Path:
    return Path(__file__).resolve().parent / "data" / "auto-maker-skill.tar.gz"


def extract_skill(archive: Path, dest_root: Path) -> Path:
    skill = unpack(archive, dest_root, SKILL_NAME)
    if read_frontmatter(skill / "SKILL.md").get("name") != SKILL_NAME:
        raise ValueError("技能身份不匹配")
    return skill


def read_frontmatter(skill_md: Path) -> dict:
    import re
    if not skill_md.is_file() or skill_md.is_symlink():
        return {}
    parts = re.split(r"(?m)^---$", skill_md.read_text(encoding="utf-8-sig"), maxsplit=2)
    if len(parts) != 3 or parts[0]:
        return {}
    try:
        data = yaml.safe_load(parts[1])
    except yaml.YAMLError:
        return {}
    return data if isinstance(data, dict) else {}


def check_dest(dest: Path) -> None:
    if dest.is_symlink() or read_frontmatter(dest / "SKILL.md").get("name") != SKILL_NAME:
        raise ValueError(f"同名目录不属于 {SKILL_NAME}，已保留 {dest}")


def install_into(target: Target, skill_src: Path, force: bool) -> str:
    dest = target.skills_dir / SKILL_NAME
    if dest.exists():
        check_dest(dest)
        if not force:
            return f"跳过（已存在） {dest}"
    old = publish(skill_src, dest, force)
    return f"已安装 {dest}" + (f" 备份 {old}" if old else "")


def uninstall_from(target: Target) -> str:
    dest = target.skills_dir / SKILL_NAME
    if not dest.exists():
        return "未安装"
    check_dest(dest)
    return f"已卸载，备份 {backup(dest)}"


def make_temp_dir() -> Path:
    return Path(tempfile.mkdtemp(prefix="auto-maker-"))
