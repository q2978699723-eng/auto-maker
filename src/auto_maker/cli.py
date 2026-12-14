"""Command line entry point: auto-maker install | list | uninstall | doctor | lint | verify | new."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tarfile
from pathlib import Path

from . import __version__
from .installer import (
    SKILL_NAME,
    TARGETS,
    Target,
    bundled_archive,
    detect_targets,
    extract_skill,
    install_into,
    make_temp_dir,
    pick_targets,
    read_frontmatter,
    resolve_target,
    uninstall_from,
)
from .demo import DemoError, release_demo
from .agent_target import (
    format_agent_findings,
    format_agent_results,
    lint_agent_dir,
    next_steps_agent,
    scaffold_agent,
    verify_agent_dir,
)
from .lint import ERROR as LINT_ERROR, format_findings, lint_preset_dir
from .probe import format_probe, probe_preset
from .run import format_run, run_gates
from .scaffold import next_steps, scaffold_preset
from .verify import VerifyError, format_results, run_verify


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="auto-maker",
        description="把 dsh-agent-builder skill 安装到本机的 agent（DeepSeek Harness / WorkBuddy / Codex / Claude）",
    )
    p.add_argument("--version", action="version", version=f"auto-maker {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    def add_target_args(sp: argparse.ArgumentParser) -> None:
        sp.add_argument(
            "--target",
            default="codex",
            help="codex（默认，兼容入口）/ auto（全部已检测到的 agent）/ all / " + " / ".join(TARGETS),
        )
        sp.add_argument("--path", help="直接指定 skills 目录（覆盖 --target）")

    ins = sub.add_parser("install", help="安装 skill")
    add_target_args(ins)
    ins.add_argument("--force", action="store_true", help="已存在时覆盖")
    ins.add_argument("--dry-run", action="store_true", help="只显示会做什么")

    rm = sub.add_parser("uninstall", help="卸载 skill")
    add_target_args(rm)

    sub.add_parser("list", help="列出本机检测到的 agent 与安装状态")

    doc = sub.add_parser("doctor", help="校验打包内容与已安装副本")
    doc.add_argument("--target", default="auto")

    ln = sub.add_parser(
        "lint",
        help="L1 静态检查 preset 产物目录（结构 / 禁 import / schema 形状 / 版本戳 / lock 哈希）",
    )
    ln.add_argument("dir", help="产物目录（DSH preset 或 Agent 插件包）")
    ln.add_argument("--spec", help="SPEC.md 路径（默认 <dir>/SPEC.md）")
    ln.add_argument("--strict", action="store_true", help="警告也算失败")
    ln.add_argument("--target", choices=["auto", "dsh", "agent"], default="auto",
                    help="auto（默认，按 plugin.yaml 判断）/ dsh / agent")

    vf = sub.add_parser(
        "verify",
        help="L2 回归：Node 直跑工具与闸门 hook，按 cases.yaml 判定，失败归因到 P 项",
    )
    vf.add_argument("dir", help="产物目录（DSH preset 或 Agent 插件包）")
    vf.add_argument("--cases", help="cases.yaml 路径（默认 <dir>/cases.yaml）")
    vf.add_argument("--target", choices=["auto", "dsh", "agent"], default="auto",
                    help="auto（默认，按 plugin.yaml 判断）/ dsh / agent")
    vf.add_argument("--tool-index", default="index.js", help="工具模块文件名（默认 index.js）")
    vf.add_argument("--timeout", type=int, default=120, help="整体超时秒数（默认 120）")
    vf.add_argument(
        "--disable",
        action="append",
        default=[],
        dest="disabled",
        metavar="PLUGIN_ID",
        help="跳过某个本地插件（可重复），用于排查承重",
    )

    rn = sub.add_parser("run", help="交付门禁：lint → verify → probe → 写 lock 与验收报告")
    rn.add_argument("dir", help="产物目录（DSH preset 或 Agent 插件包）")
    rn.add_argument("--spec", help="SPEC.md 路径（默认 <dir>/SPEC.md）")
    rn.add_argument("--cases", help="cases.yaml 路径（默认 <dir>/cases.yaml）")
    rn.add_argument("--target", choices=["auto", "dsh", "agent"], default="auto",
                    help="auto（默认，按 plugin.yaml 判断）/ dsh / agent")
    rn.add_argument("--tool-index", default="index.js", help="工具模块文件名（默认 index.js）")
    rn.add_argument("--timeout", type=int, default=120, help="整体超时秒数（默认 120）")
    rn.add_argument("--json", action="store_true", help="stdout 只输出 JSON 报告")

    pr = sub.add_parser("probe", help="承重检查：逐个禁用本地插件，检测惰性配置")
    pr.add_argument("dir", help="preset 目录")
    pr.add_argument("--cases", help="cases.yaml 路径（默认 <dir>/cases.yaml）")
    pr.add_argument("--tool-index", default="index.js", help="工具模块文件名（默认 index.js）")
    pr.add_argument("--timeout", type=int, default=120, help="整体超时秒数（默认 120）")

    dm = sub.add_parser("demo", help="释放内置售后示例并跑完整门禁（5 分钟看到成品）")
    dm.add_argument("--dir", default=".", help="释放到哪个目录（默认当前目录）")
    dm.add_argument("--force", action="store_true", help="已存在时覆盖")
    dm.add_argument("--json", action="store_true", help="stdout 只输出 JSON 报告")

    nw = sub.add_parser("new", help="从 SPEC.md 按所选模块脚手架产物目录（DSH preset 或 Agent 插件包）")
    nw.add_argument("agent_id", help="小写字母/数字/连字符，如 aftersales")
    nw.add_argument("--spec", default="SPEC.md", help="SPEC.md 路径（取标题与版本号）")
    nw.add_argument("--dir", default=".", help="输出父目录（默认当前目录）")
    nw.add_argument("--target", choices=["dsh", "agent"], default="dsh",
                    help="目标运行时：dsh（默认，preset）/ agent（插件包）")
    nw.add_argument(
        "--module",
        action="append",
        dest="modules",
        metavar="MOD",
        help=(
            "选择模块，可重复；不给则默认 persona+tools。可选: "
            + " / ".join(("persona", "tools", "ask-user", "memory", "session-query", "knowledge", "schedule", "guard", "subagent"))
            + "（persona 必选会自动加）"
        ),
    )
    return p


def cmd_list() -> int:
    found = detect_targets()
    print(f"打包版本: {__version__}    skill: {SKILL_NAME}\n")
    if not found:
        print("未检测到任何 agent 目录。")
        print("可用 --target 强制指定：" + " / ".join(TARGETS))
        return 1
    for t in found:
        state = "已安装" if (t.skills_dir / SKILL_NAME).is_dir() else "未安装"
        print(f"  {'✓' if state == '已安装' else '·'} {t.label:<20} {t.skills_dir}   [{state}]")
    missing = [k for k in TARGETS if not resolve_target(k).exists]
    if missing:
        print("\n未检测到: " + ", ".join(TARGETS[k]["label"] for k in missing))
    return 0


def destinations(args):
    if args.path:
        root = Path(args.path).expanduser()
        return [Target("custom", "自定义", root.parent, root, root.exists(), "检查发现目录")]
    return pick_targets(args.target)


def cmd_install(args: argparse.Namespace) -> int:
    targets = destinations(args)
    if args.dry_run:
        for t in targets:
            print(f"[dry-run] {t.label} {t.skills_dir / SKILL_NAME}")
        return 0
    tmp = make_temp_dir()
    try:
        src = extract_skill(bundled_archive(), tmp)
        for t in targets:
            print(t.label, install_into(t, src, args.force), t.hint)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return 0


def cmd_uninstall(args: argparse.Namespace) -> int:
    for t in destinations(args):
        print(t.label, uninstall_from(t))
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    archive = bundled_archive()
    if not archive.is_file():
        print("✗ 打包内缺少 skill 压缩包")
        return 2
    tmp = make_temp_dir()
    try:
        src = extract_skill(archive, tmp)
        fm = read_frontmatter(src / "SKILL.md")
        ok = fm.get("name") == SKILL_NAME and bool(fm.get("description"))
        print(f"{'✓' if ok else '✗'} 压缩包内 SKILL.md frontmatter（name / description）")
        refs = sorted(p.name for p in (src / "references").glob("*.md")) if (src / "references").is_dir() else []
        print(f"✓ references: {', '.join(refs) if refs else '（无）'}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    valid = ok and bool(refs)
    for t in pick_targets(args.target):
        dest = t.skills_dir / SKILL_NAME
        if dest.is_dir():
            fm = read_frontmatter(dest / "SKILL.md")
            match = fm.get("name") == SKILL_NAME and bool(fm.get("description"))
            valid = valid and match
            print(f"{'✓' if match else '✗'} {t.label}: {dest} (name={fm.get('name')})")
        else:
            print(f"· {t.label}: 未安装")
    return 0 if valid else 1


def _runtime(target: str, path: str) -> str:
    if target != "auto":
        return target
    return "agent" if (Path(path) / "plugin.yaml").is_file() else "dsh"


def cmd_lint(args: argparse.Namespace) -> int:
    if _runtime(args.target, args.dir) == "agent":
        findings = lint_agent_dir(Path(args.dir), Path(args.spec) if args.spec else None)
        print(f"lint (agent) {args.dir}")
        print(format_agent_findings(findings))
        errors = sum(1 for f in findings if f.level == LINT_ERROR)
        warns = len(findings) - errors
        if errors or (args.strict and warns > 0):
            print(f"—— {errors} 错误 / {warns} 警告")
            return 1
        if warns:
            print(f"—— {warns} 警告（--strict 可升级为失败）")
        return 0
    findings = lint_preset_dir(Path(args.dir), Path(args.spec) if args.spec else None)
    print(f"lint {args.dir}")
    print(format_findings(findings))
    errors = sum(1 for f in findings if f.level == LINT_ERROR)
    warns = len(findings) - errors
    strict_fail = args.strict and warns > 0
    if errors or strict_fail:
        print(f"—— {errors} 错误 / {warns} 警告")
        return 1
    if warns:
        print(f"—— {warns} 警告（--strict 可升级为失败）")
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    if _runtime(args.target, args.dir) == "agent":
        results = verify_agent_dir(Path(args.dir), timeout=args.timeout)
        print(f"verify (agent) {args.dir}")
        print(format_agent_results(results))
        return 0 if all(r.ok or r.skipped for r in results) else 1
    try:
        results = run_verify(
            Path(args.dir),
            Path(args.cases) if args.cases else None,
            tool_index=args.tool_index,
            timeout=args.timeout,
            disabled=args.disabled,
        )
    except VerifyError as exc:
        print(f"verify {args.dir}\n  ✗ {exc}", file=sys.stderr)
        return 2
    print(f"verify {args.dir}")
    print(format_results(results))
    return 0 if all(r.ok for r in results) else 1


def cmd_run(args: argparse.Namespace) -> int:
    if _runtime(args.target, args.dir) == "agent":
        findings = lint_agent_dir(Path(args.dir), Path(args.spec) if args.spec else None)
        errors = [f for f in findings if f.level == LINT_ERROR]
        results = verify_agent_dir(Path(args.dir), timeout=args.timeout)
        ok = not errors and all(r.ok or r.skipped for r in results)
        if args.json:
            print(json.dumps({
                "target": "agent",
                "passed": ok,
                "lint": [{"level": f.level, "code": f.code, "message": f.message} for f in findings],
                "verify": [{"name": r.name, "ok": r.ok, "skipped": r.skipped, "detail": r.detail} for r in results],
            }, ensure_ascii=False, indent=2))
        else:
            print(f"run (agent) {args.dir}")
            print(format_agent_findings(findings))
            print(format_agent_results(results))
            print("—— passed" if ok else "—— failed")
        return 0 if ok else 1
    report = run_gates(
        Path(args.dir),
        Path(args.spec) if args.spec else None,
        Path(args.cases) if args.cases else None,
        timeout=args.timeout,
        tool_index=args.tool_index,
    )
    if args.json:
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    else:
        print(format_run(report))
    return {"passed": 0, "failed": 1, "blocked": 2}.get(report.status, 1)


def cmd_probe(args: argparse.Namespace) -> int:
    try:
        report = probe_preset(
            Path(args.dir),
            Path(args.cases) if args.cases else None,
            timeout=args.timeout,
            tool_index=args.tool_index,
        )
    except VerifyError as exc:
        print(f"probe {args.dir}\n  ✗ {exc}", file=sys.stderr)
        return 2
    print(f"probe {args.dir}")
    print(format_probe(report))
    if report.ok or report.skipped:
        return 0
    return 1


def cmd_demo(args: argparse.Namespace) -> int:
    try:
        target = release_demo(Path(args.dir), force=args.force)
    except DemoError as exc:
        print(f"demo 失败：{exc}", file=sys.stderr)
        return 2
    print(f"已释放示例: {target}", file=sys.stderr)
    report = run_gates(target)
    if args.json:
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    else:
        print(format_run(report))
    return {"passed": 0, "failed": 1, "blocked": 2}.get(report.status, 1)


def cmd_new(args: argparse.Namespace) -> int:
    spec = Path(args.spec) if args.spec else None
    if args.target == "agent":
        out = scaffold_agent(args.agent_id, spec, Path(args.dir), modules=args.modules)
        print(next_steps_agent(out, spec))
        return 0
    preset = scaffold_preset(args.agent_id, spec, Path(args.dir), modules=args.modules)
    print(next_steps(preset, spec))
    return 0


def main(argv=None) -> int:
    # Windows 控制台默认 GBK，✗/⚠/中文会直接 UnicodeEncodeError；统一按 UTF-8 输出
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    args = build_parser().parse_args(argv)
    try:
        if getattr(args, "timeout", 1) <= 0:
            raise ValueError("超时必须为正秒数")
        if getattr(args, "spec", None) and not Path(args.spec).is_file():
            if args.command != "new" or args.spec != "SPEC.md":
                raise ValueError(f"找不到定义文件 {args.spec}")
        return dispatch(args)
    except (OSError, ValueError, VerifyError, tarfile.TarError) as exc:
        print(f"错误 {exc}", file=sys.stderr)
        return 2


def dispatch(args):
    if args.command == "install":
        return cmd_install(args)
    if args.command == "uninstall":
        return cmd_uninstall(args)
    if args.command == "list":
        return cmd_list()
    if args.command == "doctor":
        return cmd_doctor(args)
    if args.command == "lint":
        return cmd_lint(args)
    if args.command == "verify":
        return cmd_verify(args)
    if args.command == "run":
        return cmd_run(args)
    if args.command == "probe":
        return cmd_probe(args)
    if args.command == "demo":
        return cmd_demo(args)
    if args.command == "new":
        return cmd_new(args)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
