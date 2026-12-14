"""auto-maker run：交付前门禁 = lint → verify → probe → lock/acceptance。

失败语义：
- 退出码 0：全绿，lock 与 acceptance 已写
- 退出码 1：门禁不通过（lint 错误 / 用例失败 / 惰性配置 / 基线失败）
- 退出码 2：环境或用法错误（目录不存在、无 node、无 PyYAML）

失败时写 acceptance（状态 failed/blocked），但不写、不覆盖 lock。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, List, Optional

from . import __version__
from .lint import ERROR, lint_preset_dir
from .lock import build_lock, write_lock
from .probe import ProbeReport, format_probe, probe_preset
from .verify import (
    CaseResult,
    VerifyError,
    discover_plugins,
    format_results,
    load_cases,
    run_verify,
)


@dataclass
class StepResult:
    name: str
    status: str  # pass / fail / skip
    detail: str = ""
    data: Any = None


@dataclass
class RunReport:
    preset_dir: Path
    status: str = "failed"  # passed / failed / blocked
    spec_version: str = ""
    steps: List[StepResult] = field(default_factory=list)
    verify_results: List[CaseResult] = field(default_factory=list)
    probe: Optional[ProbeReport] = None
    lock_path: Optional[Path] = None
    acceptance_md: Optional[Path] = None
    acceptance_json: Optional[Path] = None

    def to_dict(self) -> dict:
        return {
            "preset": str(self.preset_dir),
            "status": self.status,
            "spec_version": self.spec_version,
            "tool_version": __version__,
            "steps": [{"name": s.name, "status": s.status, "detail": s.detail} for s in self.steps],
            "cases": [
                {
                    "name": r.name,
                    "kind": r.kind,
                    "target": r.tool or ("hook" if r.kind == "hook" else ""),
                    "spec": r.spec,
                    "acceptance": r.acceptance,
                    "ok": r.ok,
                    "detail": r.detail,
                }
                for r in self.verify_results
            ],
            "probe": None
            if self.probe is None
            else {
                "skipped": self.probe.skipped,
                "baseline_failed": self.probe.baseline_failed,
                "plugins": [
                    {"id": p.id, "status": p.status, "changed": p.changed}
                    for p in self.probe.plugins
                ],
            },
        }


def _spec_version(preset_dir: Path, spec_path=None) -> str:
    from .lock import _spec_info  # 与 lock 使用同一套解析，避免两处口径

    return _spec_info(preset_dir, spec_path)[0]


def run_gates(
    preset_dir: Path,
    spec_path: Optional[Path] = None,
    cases_path: Optional[Path] = None,
    timeout: int = 120,
    tool_index: str = "index.js",
) -> RunReport:
    preset_dir = Path(preset_dir).expanduser()
    report = RunReport(preset_dir=preset_dir)

    if not preset_dir.is_dir():
        report.status = "blocked"
        report.steps.append(StepResult("前置", "fail", f"目录不存在: {preset_dir}"))
        return report

    # 1) lint：run 自己会重建 lock，所以这里不查旧 lock
    findings = lint_preset_dir(preset_dir, Path(spec_path) if spec_path else None, check_lock=False)
    errors = [f for f in findings if f.level == ERROR]
    warns = len(findings) - len(errors)
    report.spec_version = _spec_version(preset_dir, spec_path)
    if errors:
        report.steps.append(StepResult("L1 lint", "fail", f"{len(errors)} 错误 / {warns} 警告"))
        report.status = "failed"
        _write_acceptance(report)
        return report
    report.steps.append(StepResult("L1 lint", "pass", f"{warns} 警告" if warns else "全部通过"))

    # 2) verify：工具 + 闸门；纯 persona/知识 agent 没有本地插件时跳过 L2
    cases_file = Path(cases_path) if cases_path else preset_dir / "cases.yaml"
    try:
        plugins = discover_plugins(preset_dir, tool_index)
    except VerifyError as exc:
        report.steps.append(StepResult("L2 verify", "fail", str(exc)))
        report.status = "blocked"
        _write_acceptance(report)
        return report
    if not plugins:
        report.steps.append(StepResult("L2 verify", "skip", "没有本地插件（纯 persona/知识 agent），无 L2 可机跑项"))
        report.steps.append(StepResult("L2.5 probe", "skip", "没有本地插件"))
        lock = build_lock(preset_dir, Path(spec_path) if spec_path else None, None)
        report.lock_path = write_lock(preset_dir, lock)
        report.steps.append(StepResult("lock", "pass", report.lock_path.name))
        report.status = "passed"
        _write_acceptance(report)
        return report

    if not cases_file.is_file():
        report.steps.append(StepResult("L2 verify", "fail", f"缺少 {cases_file.name}"))
        report.status = "failed"
        _write_acceptance(report)
        return report

    try:
        cases = load_cases(cases_file)
        results = run_verify(preset_dir, cases_file, tool_index=tool_index, timeout=timeout)
    except VerifyError as exc:
        report.steps.append(StepResult("L2 verify", "fail", str(exc)))
        report.status = "blocked"
        _write_acceptance(report)
        return report
    report.verify_results = results
    failed = [r for r in results if not r.ok]
    if failed:
        report.steps.append(StepResult("L2 verify", "fail", f"{len(failed)}/{len(results)} 条失败"))
        report.status = "failed"
        _write_acceptance(report)
        return report
    report.steps.append(StepResult("L2 verify", "pass", f"{len(results)}/{len(results)} 通过"))

    # 3) probe：承重检查
    try:
        probe = probe_preset(preset_dir, cases_file, timeout=timeout, tool_index=tool_index)
    except VerifyError as exc:
        report.steps.append(StepResult("L2.5 probe", "fail", str(exc)))
        report.status = "blocked"
        _write_acceptance(report)
        return report
    report.probe = probe
    if probe.skipped:
        report.steps.append(StepResult("L2.5 probe", "skip", "没有 patch 本地插件"))
    elif probe.baseline_failed:
        report.steps.append(StepResult("L2.5 probe", "fail", "基线未通过"))
        report.status = "failed"
        _write_acceptance(report)
        return report
    else:
        inert = [p.id for p in probe.plugins if p.status != "active"]
        if inert:
            report.steps.append(StepResult("L2.5 probe", "fail", f"惰性插件: {', '.join(inert)}"))
            report.status = "failed"
            _write_acceptance(report)
            return report
        report.steps.append(StepResult("L2.5 probe", "pass", f"{len(probe.plugins)} 个插件均承重"))

    # 4) 全绿才写 lock
    lock = build_lock(preset_dir, Path(spec_path) if spec_path else None, cases)
    report.lock_path = write_lock(preset_dir, lock)
    report.steps.append(StepResult("lock", "pass", report.lock_path.name))
    report.status = "passed"
    _write_acceptance(report)
    return report


def _write_acceptance(report: RunReport) -> None:
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    data = report.to_dict()
    data["generated_at"] = stamp
    report.acceptance_json = Path(report.preset_dir) / "acceptance.json"
    report.acceptance_json.write_bytes(
        (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    )
    report.acceptance_md = Path(report.preset_dir) / "acceptance.md"
    report.acceptance_md.write_bytes(_acceptance_md(report, stamp).encode("utf-8"))


def _acceptance_md(report: RunReport, stamp: str) -> str:
    status_label = {"passed": "通过", "failed": "未通过", "blocked": "环境阻断"}.get(report.status, report.status)
    lines = [
        f"# 验收报告：{report.preset_dir.name}",
        "",
        f"- 结论：**{status_label}**",
        f"- 生成时间：{stamp}",
        f"- auto-maker：{__version__}",
        f"- SPEC 版本：v{report.spec_version or '?'}",
        "",
        "## 门禁",
        "",
        "| 步骤 | 状态 | 说明 |",
        "|---|---|---|",
    ]
    icon = {"pass": "✅", "fail": "✗", "skip": "·"}
    for step in report.steps:
        lines.append(f"| {step.name} | {icon.get(step.status, step.status)} | {step.detail} |")

    if report.verify_results:
        lines += ["", "## 用例", "", "| 用例 | 类型 | 归因 | 验收项 | 结果 |", "|---|---|---|---|---|"]
        for r in report.verify_results:
            target = r.kind if r.kind == "hook" else r.tool
            lines.append(
                f"| {r.name} | {target} | {r.spec or '-'} | {r.acceptance or '-'} | {'✅' if r.ok else '✗ ' + r.detail} |"
            )

    if report.probe and not report.probe.skipped:
        lines += ["", "## 承重检查", "", "```", format_probe(report.probe), "```"]

    lines += ["", "## 实测范围", ""]
    if any(step.name == "L1 lint" and step.status == "pass" for step in report.steps):
        lines.append("- L1 静态检查未发现阻断错误。")
    if report.verify_results:
        lines.append(
            f"- L2 verify：{sum(1 for r in report.verify_results if r.ok)}/{len(report.verify_results)} 条用例通过（工具语义与闸门单测）。"
        )
    else:
        lines.append("- L2 verify：未得到用例结果，原因见门禁记录。")
    if report.probe and report.probe.ok and report.probe.plugins and not report.probe.skipped:
        lines.append("- 承重检查：每个本地插件禁用后都有用例变红。")
    lines += [
        "",
        "## 未证明（L3 人工）",
        "",
        "- 装配是否生效（preset 是否被运行时加载）。",
        "- persona 话术、确认卡、记忆召回、转人工路径。",
        "- 循环上限（T10）与真实会话中的闸门可见结果。",
        "",
    ]
    if report.status != "passed":
        lines += [
            "## 阻断项",
            "",
            *[f"- {s.name}：{s.detail}" for s in report.steps if s.status == "fail"],
            "",
        ]
    return "\n".join(lines)


def format_run(report: RunReport) -> str:
    lines = [f"run {report.preset_dir}"]
    icon = {"pass": "✅", "fail": "✗", "skip": "·"}
    for step in report.steps:
        lines.append(f"  {icon.get(step.status, step.status)} {step.name}：{step.detail}")
    if report.verify_results:
        lines.append(format_results(report.verify_results))
    if report.probe and not report.probe.skipped:
        lines.append(format_probe(report.probe))
    if report.acceptance_md:
        lines.append(f"  → 报告：{report.acceptance_md}")
    if report.lock_path:
        lines.append(f"  → 回执：{report.lock_path}")
    lines.append(f"  —— 结论：{report.status}")
    return "\n".join(lines)