"""L1 静态检查：preset 产物目录的结构、禁用 import、工具 schema 形状、SPEC 版本戳。

证明范围（写验收结论时用）：L1 只证明「产物合法」，不证明任何行为。
行为要靠 L2（auto-maker verify）与 L3（Web UAT）。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, List, Optional

from .lock import diff_lock

try:
    import yaml
except ImportError:  # pragma: no cover - 依赖缺失时给出可读错误
    yaml = None

ERROR = "error"
WARN = "warn"

SPEC_VERSION_RE = re.compile(r"版本\s*/\s*日期[^：:\n]*[：:]\s*v?(\d+(?:\.\d+)*)")
STAMP_RE = re.compile(r"^\s*#\s*spec-version\s*[:：]\s*v?(\d+(?:\.\d+)*)", re.MULTILINE)
# 只锚定真实 import 语法（注释里提到 @deepseek-ai/ 不算）
FORBIDDEN_IMPORT_RE = re.compile(
    r"(?:from\s+['\"]@deepseek-ai/[^'\"]*['\"]"
    r"|import\s+['\"]@deepseek-ai/[^'\"]*['\"]"
    r"|import\s*\(\s*['\"]@deepseek-ai/[^'\"]*['\"]"
    r"|require\s*\(\s*['\"]@deepseek-ai/[^'\"]*['\"])"
)
PRESET_ROW_NAME = "@deepseek-ai/dsh-agent-preset"


@dataclass
class Finding:
    level: str  # ERROR / WARN
    code: str
    message: str


# ---------------------------------------------------------------------------
# YAML 解析（容忍 Cordis 的 !!js 表达式标签）
# ---------------------------------------------------------------------------

def _load_patch_yaml(text: str) -> Any:
    """safe_load 的宽松版：!!js 标签按原文透传，不参与结构判断。"""
    if yaml is None:
        raise RuntimeError("需要 PyYAML：pip install pyyaml")

    class Lenient(yaml.SafeLoader):
        pass

    def _unknown(loader, tag_suffix, node):
        if isinstance(node, yaml.ScalarNode):
            return "!!%s %s" % (tag_suffix, node.value)
        return None

    Lenient.add_multi_constructor("!", _unknown)
    try:
        return yaml.load(text, Loader=Lenient)
    except yaml.YAMLError:
        # 兜底：把 !!xxx 表达式标签剥掉再试一次
        stripped = re.sub(r"!!\w+\s+", "", text)
        return yaml.safe_load(stripped)


# ---------------------------------------------------------------------------
# 工具注册块的静态抽取（brace matching，遇字符串跳过）
# ---------------------------------------------------------------------------

def _register_blocks(js_text: str) -> List[str]:
    blocks: List[str] = []
    for m in re.finditer(r"ctx\.tools\.register\s*\(", js_text):
        start = m.end()
        depth = 1
        i = start
        while i < len(js_text) and depth > 0:
            ch = js_text[i]
            if ch in "{([":
                depth += 1
            elif ch in "})]":
                depth -= 1
            elif ch in "\"'`":
                quote = ch
                i += 1
                while i < len(js_text) and js_text[i] != quote:
                    if js_text[i] == "\\":
                        i += 1
                    i += 1
            i += 1
        if depth == 0:
            blocks.append(js_text[start:i])
        # 括号不配平的块直接跳过（不给假阴性也不给假阳性）
    return blocks


def _check_tool_shape(block: str) -> List[str]:
    """返回该注册块的问题列表（启发式，警告级）。"""
    problems = []
    if not re.search(r"\bname\s*:\s*['\"]", block):
        problems.append("缺少 name")
    if not re.search(r"\bexecute\s*[:=(]", block):
        problems.append("缺少 execute")
    if not re.search(r"\bparameters\s*:\s*\{", block):
        problems.append("缺少 parameters")
    elif not re.search(r"type\s*:\s*['\"]object['\"]", block):
        problems.append("parameters 必须是标准 JSON Schema（type: 'object'）")
    if re.search(r"properties\s*:\s*\{", block) and not re.search(r"\brequired\s*:\s*\[", block):
        problems.append("有 properties 但缺 required 数组")
    if not re.search(r"\boutput\s*:\s*\{", block):
        problems.append("缺少 output")
    else:
        if not re.search(r"\bschema\s*:", block):
            problems.append("output.schema 必填")
        if not re.search(r"\brender\s*:", block):
            problems.append("output.render 必填")
    return problems


# ---------------------------------------------------------------------------
# 主入口
# ---------------------------------------------------------------------------

def lint_preset_dir(
    preset_dir: Path,
    spec_path: Optional[Path] = None,
    check_lock: bool = True,
) -> List[Finding]:
    findings: List[Finding] = []
    add = findings.append
    cases_parsed: List[Any] = []

    preset_dir = Path(preset_dir).expanduser()
    if not preset_dir.is_dir():
        add(Finding(ERROR, "dir-missing", f"目录不存在: {preset_dir}"))
        return findings

    # --- package.json ---
    pkg_path = preset_dir / "package.json"
    pkg: dict = {}
    if not pkg_path.is_file():
        add(Finding(ERROR, "pkg-missing", "缺少 package.json"))
    else:
        try:
            pkg = json.loads(pkg_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            add(Finding(ERROR, "pkg-bad-json", f"package.json 不是合法 JSON: {exc}"))

    if not isinstance(pkg, dict):
        return [Finding(ERROR, "pkg-bad-json", "package.json 必须是对象")]
    dsh = pkg.get("dsh")
    bundle = dsh.get("bundle") if isinstance(dsh, dict) else None
    patch_ref = bundle.get("patch") if isinstance(bundle, dict) else None
    if patch_ref and patch_ref not in ("./cordis.patch.yml", "cordis.patch.yml"):
        return [Finding(ERROR, "patch-invalid", "只接受包内 cordis.patch.yml")]
    if not patch_ref:
        add(Finding(ERROR, "pkg-no-patch", 'package.json 缺少 dsh.bundle.patch 指向 cordis.patch.yml'))
        patch_path = preset_dir / "cordis.patch.yml"
        if not patch_path.is_file():
            add(Finding(ERROR, "patch-missing", "目录里也没有 cordis.patch.yml"))
    else:
        patch_path = preset_dir / patch_ref
        if not patch_path.is_file():
            add(Finding(ERROR, "patch-missing", f"dsh.bundle.patch 指向的文件不存在: {patch_ref}"))

    # --- index.js 与 exports ---
    index_path = preset_dir / "index.js"
    has_index = index_path.is_file()
    if has_index:
        exports = pkg.get("exports")
        if not (isinstance(exports, dict) and exports.get(".") == "./index.js"):
            add(Finding(ERROR, "pkg-no-exports", '有 index.js 时 package.json 需 "exports": { ".": "./index.js" }'))

    # --- 禁止 import @deepseek-ai/*（profile 里解析不到，实测 ERR_MODULE_NOT_FOUND）---
    for js in sorted(preset_dir.glob("*.js")) + sorted(preset_dir.glob("*.mjs")):
        try:
            text = js.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            if FORBIDDEN_IMPORT_RE.search(line):
                add(Finding(ERROR, "forbidden-import", f"{js.name}:{lineno} import 了 @deepseek-ai/* —— preset 插件解析不到该包（ERR_MODULE_NOT_FOUND），应直接传普通对象给 ctx.tools.register()"))

    # --- cordis.patch.yml 结构 ---
    patch_data = None
    if patch_path.is_file():
        text = patch_path.read_text(encoding="utf-8")
        try:
            patch_data = _load_patch_yaml(text)
        except Exception as exc:  # yaml.YAMLError / RuntimeError
            add(Finding(ERROR, "patch-bad-yaml", f"cordis.patch.yml 无法解析: {exc}"))

    rows: List[dict] = []

    def _walk(node: Any) -> None:
        if isinstance(node, dict):
            if "id" in node:
                rows.append(node)
            for v in node.values():
                _walk(v)
        elif isinstance(node, list):
            for v in node:
                _walk(v)

    if patch_path.is_file() and patch_data is None:
        add(Finding(ERROR, "patch-empty", "空白或无效的 patch"))
    if patch_data is not None:
        _walk(patch_data)
        ids = [str(r.get("id")) for r in rows]
        dup = sorted({i for i in ids if ids.count(i) > 1})
        if dup:
            add(Finding(ERROR, "plugin-dup-id", f"插件行 id 重复: {', '.join(dup)}"))
        if not any(r.get("name") == PRESET_ROW_NAME for r in rows):
            add(Finding(ERROR, "no-preset-row", f"缺少 preset 行（name: {PRESET_ROW_NAME}）"))
        if has_index and not any(str(r.get("name", "")).endswith("index.js") for r in rows):
            add(Finding(ERROR, "index-not-referenced", "有 index.js 但 patch 里没有 name: './index.js' 的插件行"))
        if not has_index and any(str(r.get("name", "")).endswith("index.js") for r in rows):
            add(Finding(ERROR, "index-missing", "patch 引用了 './index.js' 但目录里没有该文件"))

    # --- 工具 schema 形状（启发式，警告级）---
    if has_index:
        js_text = index_path.read_text(encoding="utf-8")
        blocks = _register_blocks(js_text)
        if "ctx.tools.register" in js_text and not blocks:
            add(Finding(WARN, "tool-unparsed", "检测到 ctx.tools.register 但无法静态解析块（含反引号/花括号字符串？），需人工确认 schema 形状"))
        for block in blocks:
            for problem in _check_tool_shape(block):
                name_m = re.search(r"\bname\s*:\s*['\"]([^'\"]+)", block)
                tool_name = name_m.group(1) if name_m else "(未知工具)"
                add(Finding(WARN, "tool-shape", f"工具 {tool_name}: {problem}"))

    # --- cases.yaml ---
    cases_path = preset_dir / "cases.yaml"
    if not cases_path.is_file():
        add(Finding(WARN, "cases-missing", "缺少 cases.yaml —— 无法做 L2 工具级回归（auto-maker verify）"))
    elif yaml is not None:
        try:
            cases = yaml.safe_load(cases_path.read_text(encoding="utf-8")) or []
        except yaml.YAMLError as exc:
            add(Finding(ERROR, "cases-bad-yaml", f"cases.yaml 无法解析: {exc}"))
            cases = []
        if not isinstance(cases, list):
            add(Finding(ERROR, "cases-bad-root", "cases.yaml 顶层应为用例列表"))
            cases = []
        cases_parsed = cases
        hook_events = ("agent/pre-step", "tools/pre-execute", "tools/post-execute")
        decisions = ("allow", "deny", "ask", "accept", "block", "reject", "enter", "none")
        for idx, case in enumerate(cases, 1):
            if not isinstance(case, dict):
                add(Finding(ERROR, "cases-bad-entry", f"cases.yaml 第 {idx} 条不是映射"))
                continue
            label = case.get("name") or f"第 {idx} 条"
            kind = str(case.get("kind") or "tool")
            if kind not in ("tool", "hook"):
                add(Finding(ERROR, "cases-bad-kind", f"用例「{label}」kind 只能是 tool/hook，当前是 {kind!r}"))
            if kind == "tool" and not case.get("tool"):
                add(Finding(ERROR, "cases-no-tool", f"用例「{label}」缺 tool"))
            if kind == "hook":
                event = str(case.get("event") or "")
                if event not in hook_events:
                    add(Finding(ERROR, "cases-bad-event", f"用例「{label}」hook 的 event 必须是 {' / '.join(hook_events)}"))
                expect = case.get("expect") or {}
                if isinstance(expect, dict) and "decision" in expect and expect["decision"] not in decisions:
                    add(Finding(ERROR, "cases-bad-decision", f"用例「{label}」expect.decision={expect['decision']!r} 不在允许集合内"))
            if not case.get("expect"):
                add(Finding(ERROR, "cases-no-expect", f"用例「{label}」缺 expect（tool 至少给 code；hook 给 decision）"))
            if not case.get("spec"):
                add(Finding(WARN, "cases-no-spec", f"用例「{label}」没标 spec: Pxx —— 失败时无法归因到 SPEC 的 P 项"))
        has_local_plugin = any(str(r.get("name", "")).startswith("./") for r in rows)
        hook_cases = [c for c in cases if isinstance(c, dict) and (c.get("kind") or "tool") == "hook"]
        tool_cases = [c for c in cases if isinstance(c, dict) and (c.get("kind") or "tool") == "tool"]
        if hook_cases and not has_local_plugin:
            add(Finding(ERROR, "cases-hook-no-plugin", "有 hook 用例，但 patch 里没有本地插件行（name: ./xxx.js）——闸门不会被加载"))
        if tool_cases and not has_local_plugin:
            add(Finding(ERROR, "cases-tool-no-plugin", "有 tool 用例，但 patch 里没有本地插件行（name: ./xxx.js）——工具不会被加载"))

    # --- SPEC 版本戳 ---
    if spec_path is None:
        cand = preset_dir / "SPEC.md"
        spec_path = cand if cand.is_file() else None
    if spec_path is None:
        add(Finding(WARN, "spec-missing", "未找到 SPEC.md（默认 <preset目录>/SPEC.md，可用 --spec 指定），跳过版本戳校验"))
    else:
        spec_text = Path(spec_path).read_text(encoding="utf-8")
        m = SPEC_VERSION_RE.search(spec_text)
        if not m:
            add(Finding(WARN, "spec-no-version", "SPEC.md 里没找到「版本 / 日期：vX.Y」行，跳过版本戳校验"))
        elif patch_path.is_file():
            spec_v = m.group(1)
            s = STAMP_RE.search(patch_path.read_text(encoding="utf-8"))
            if not s:
                add(Finding(ERROR, "stamp-missing", f"cordis.patch.yml 头部缺 # spec-version: v{spec_v}（与 SPEC.md 一致）"))
            elif s.group(1) != spec_v:
                add(Finding(ERROR, "stamp-mismatch", f"SPEC.md 是 v{spec_v}，产物标的是 v{s.group(1)} —— SPEC 与产物漂移。先改 SPEC→升版本→重新生成，不要手改产物"))

    # --- lock 漂移（最后做：此时 SPEC 与 cases 都已解析）---
    if check_lock:
        for level, code, msg in diff_lock(preset_dir, spec_path, cases_parsed):
            add(Finding(ERROR if level == "error" else WARN, code, msg))

    return findings


def format_findings(findings: List[Finding]) -> str:
    if not findings:
        return "  ✓ 全部通过"
    lines = []
    for f in findings:
        mark = "✗" if f.level == ERROR else "⚠"
        lines.append(f"  {mark} [{f.code}] {f.message}")
    return "\n".join(lines)
