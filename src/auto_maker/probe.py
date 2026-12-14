"""L2.5 承重检查：逐个禁用本地插件，确认它真的在改变用例结果。

禁用的实现是把插件 id 传给 Node harness，让它跳过 apply——等价于「没挂这一行」。
若禁用后没有任何用例变红，这个插件就是惰性配置（inert），不能写「已证明」。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

from .verify import CaseResult, Plugin, discover_plugins, run_verify


@dataclass
class PluginProbe:
    id: str
    status: str  # active / inert
    changed: List[str] = field(default_factory=list)


@dataclass
class ProbeReport:
    baseline: List[CaseResult] = field(default_factory=list)
    plugins: List[PluginProbe] = field(default_factory=list)
    ok: bool = True
    baseline_failed: bool = False
    skipped: bool = False


def probe_preset(
    preset_dir: Path,
    cases_path: Optional[Path] = None,
    timeout: int = 120,
    tool_index: str = "index.js",
) -> ProbeReport:
    preset_dir = Path(preset_dir).expanduser()
    plugins: List[Plugin] = [p for p in discover_plugins(preset_dir, tool_index) if p.from_patch]
    if not plugins:
        return ProbeReport(skipped=True)

    baseline = run_verify(preset_dir, cases_path, tool_index=tool_index, timeout=timeout)
    if any(not r.ok for r in baseline):
        return ProbeReport(baseline=baseline, baseline_failed=True, ok=False)

    probes: List[PluginProbe] = []
    for plugin in plugins:
        variant = run_verify(
            preset_dir,
            cases_path,
            tool_index=tool_index,
            timeout=timeout,
            disabled=[plugin.id],
        )
        changed = [
            base.name
            for base, after in zip(baseline, variant)
            if base.ok and not after.ok
        ]
        probes.append(
            PluginProbe(
                id=plugin.id,
                status="active" if changed else "inert",
                changed=changed,
            )
        )
    return ProbeReport(baseline=baseline, plugins=probes, ok=all(p.status == "active" for p in probes))


def format_probe(report: ProbeReport) -> str:
    if report.skipped:
        return "  · 没有 patch 本地插件，跳过承重检查"
    if report.baseline_failed:
        return "  ✗ 基线未通过，先修 verify 失败项再做承重检查"
    lines = []
    for p in report.plugins:
        if p.status == "active":
            sample = f"（例如 {p.changed[0]}）" if p.changed else ""
            lines.append(f"  ✅ {p.id}：承重（禁用后 {len(p.changed)} 条用例变红）{sample}")
        else:
            lines.append(f"  ✗ {p.id}：惰性 —— 禁用后没有任何用例变红，说明它没有改变行为；补用例或删掉这一行")
    return "\n".join(lines)