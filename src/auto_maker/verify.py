"""L2 回归：用 Node 直跑 preset 的本地插件，按 cases.yaml 判定，失败归因到 P 项。

支持两类用例：
- kind: tool（默认）——直接调用 ctx.tools.register 注册的工具
- kind: hook——按事件触发 ctx.on 注册的闸门；判定返回值 kind/reason

证明范围：只证明「工具语义」与「闸门单测」。
不经过 dsh，因此不证明装配、persona 编排与话术 —— 那些是 L3（Web UAT）的事。
"""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, List, Optional, Sequence, Tuple

try:
    import yaml
except ImportError:  # pragma: no cover - 依赖缺失时给出可读错误
    yaml = None

HOOK_EVENTS = ("agent/pre-step", "tools/pre-execute", "tools/post-execute")


class VerifyError(Exception):
    """环境或用法错误（退出码 2），不是业务用例失败。"""


HARNESS = r"""
// auto-maker L2 harness：加载本地插件并执行用例（不经过 dsh；schema 形状由 L1 lint 静态保证）
import { pathToFileURL } from 'node:url'
import { readFile } from 'node:fs/promises'

const [, , manifestPath, casesPath, disabledPath] = process.argv
if (!manifestPath || !casesPath || !disabledPath) {
  console.error('usage: node harness.mjs <manifest.json> <cases.json> <disabled.json>')
  process.exit(2)
}

const manifest = JSON.parse(await readFile(manifestPath, 'utf8'))
const cases = JSON.parse(await readFile(casesPath, 'utf8'))
const disabled = new Set(JSON.parse(await readFile(disabledPath, 'utf8')))

const tools = new Map()
const listeners = new Map()
const ctx = {
  tools: { register: (tool) => tools.set(tool.name, tool) },
  on: (event, handler) => {
    if (!listeners.has(event)) listeners.set(event, [])
    listeners.get(event).push(handler)
  },
  logger: console,
  config: manifest.config || {},
}

for (const plugin of manifest.plugins || []) {
  if (disabled.has(plugin.id)) continue
  let mod
  try {
    mod = await import(pathToFileURL(plugin.path).href)
  } catch (err) {
    console.error('插件加载失败 ' + plugin.id + ': ' + String(err?.message ?? err))
    process.exit(2)
  }
  if (typeof mod.apply !== 'function') {
    console.error('插件 ' + plugin.id + ' 没有导出 apply(ctx)')
    process.exit(2)
  }
  await mod.apply(ctx)
}

async function chain(handlers, index, invoke, terminal) {
  if (index >= handlers.length) return terminal()
  const next = () => chain(handlers, index + 1, invoke, terminal)
  return invoke(handlers[index], next)
}

function normalize(decision, fallback) {
  if (!decision) return { decision: fallback }
  if (typeof decision === 'string') return { decision }
  return {
    decision: decision.kind ?? fallback,
    reason: decision.reason ?? null,
    feedback: decision.feedback ?? null,
    value: decision.value ?? null,
    content: decision.content ?? null,
    additionalContexts: decision.additionalContexts ?? null,
  }
}

async function runHook(c) {
  const event = c.event
  const handlers = listeners.get(event) || []
  if (handlers.length === 0) return { decision: 'none' }

  if (event === 'agent/pre-step') {
    const payload = c.args || {}
    const decision = await chain(handlers, 0, (fn, next) => fn(payload, next), () => ({ kind: 'enter' }))
    return normalize(decision, 'enter')
  }
  if (event === 'tools/post-execute') {
    const exec = { name: c.args?.name, arguments: c.args?.arguments ?? {} }
    const result = c.args?.result ?? { isError: false, value: null }
    const decision = await chain(handlers, 0, (fn, next) => fn(exec, result, next), () => ({ kind: 'accept', value: result.value }))
    return normalize(decision, 'accept')
  }
  const exec = { name: c.args?.name, arguments: c.args?.arguments ?? {} }
  const decision = await chain(handlers, 0, (fn, next) => fn(exec, next), () => ({ kind: 'allow' }))
  return normalize(decision, 'allow')
}

const results = []
const baseConfig = manifest.config || {}
for (const c of cases) {
  const kind = c.kind || 'tool'
  ctx.config = c.config ? { ...baseConfig, ...c.config } : baseConfig
  try {
    if (kind === 'hook') {
      results.push({ name: c.name, kind, event: c.event, value: await runHook(c) })
      continue
    }
    const tool = tools.get(c.tool)
    if (!tool) {
      results.push({ name: c.name, kind, tool: c.tool, error: '工具未注册: ' + c.tool })
      continue
    }
    const timeoutMs = (c.timeoutSec ?? 10) * 1000
    let timer
    try {
      const value = await Promise.race([
        Promise.resolve(tool.execute(c.args ?? {}, { name: c.tool, arguments: c.args ?? {} })),
        new Promise((_, reject) => {
          timer = setTimeout(() => reject(new Error('执行超时（>' + timeoutMs / 1000 + 's）')), timeoutMs)
        }),
      ])
      results.push({ name: c.name, kind, tool: c.tool, value })
    } finally {
      clearTimeout(timer)
    }
  } catch (err) {
    results.push({ name: c.name, kind, tool: c.tool, event: c.event, error: String(err?.message ?? err) })
  }
}
process.stdout.write(JSON.stringify(results))
"""


@dataclass
class Plugin:
    id: str
    path: Path
    from_patch: bool = True


@dataclass
class CaseResult:
    name: str
    tool: str
    spec: str
    ok: bool
    detail: str = ""
    kind: str = "tool"
    acceptance: str = ""


def _load_patch(patch_path: Path) -> Any:
    """与 lint 一致的宽松解析：!!js 标签按原文透传。"""
    if yaml is None:
        raise VerifyError("需要 PyYAML：pip install pyyaml")

    from .lint import _load_patch_yaml
    return _load_patch_yaml(patch_path.read_text(encoding="utf-8"))


def discover_plugins(preset_dir: Path, tool_index: str = "index.js") -> List[Plugin]:
    """从 patch 里找出本地插件行（name 以 ./ 开头），并保证 tools 模块可测。"""
    preset_dir = Path(preset_dir).expanduser()
    plugins: List[Plugin] = []
    seen = set()
    patch_path = preset_dir / "cordis.patch.yml"
    if patch_path.is_file():
        try:
            data = _load_patch(patch_path)
        except Exception as exc:  # noqa: BLE001 - 交给调用方按环境错误处理
            raise VerifyError(f"cordis.patch.yml 无法解析: {exc}")
        rows: List[dict] = []

        def walk(node: Any) -> None:
            if isinstance(node, dict):
                if "id" in node and "name" in node:
                    rows.append(node)
                for v in node.values():
                    walk(v)
            elif isinstance(node, list):
                for v in node:
                    walk(v)

        walk(data)
        for row in rows:
            name = str(row.get("name") or "")
            if not name.startswith("./"):
                continue
            path = (preset_dir / name[2:]).resolve()
            if preset_dir.resolve() not in path.parents or not path.is_file():
                raise VerifyError(f"本地插件缺失或超出目录 {name}")
            pid = str(row.get("id") or path.name)
            if pid in seen:
                continue
            seen.add(pid)
            plugins.append(Plugin(pid, path, from_patch=True))

    index_path = (preset_dir / tool_index).resolve()
    if preset_dir.resolve() not in index_path.parents:
        raise VerifyError("工具文件必须在产物目录内")
    if index_path.is_file() and not any(p.path == index_path for p in plugins):
        plugins.append(Plugin("__index__", index_path, from_patch=False))
    return plugins


def _load_cases(cases_path: Path) -> List[dict]:
    if yaml is None:
        raise VerifyError("需要 PyYAML：pip install pyyaml")
    text = Path(cases_path).read_text(encoding="utf-8")
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise VerifyError(f"用例 YAML 错误 {exc}") from exc
    if data is None:
        data = []
    if not isinstance(data, list):
        raise VerifyError(f"cases.yaml 应是用例列表，当前是 {type(data).__name__}")
    if not data:
        raise VerifyError("没有可执行用例")
    cases = []
    for idx, case in enumerate(data, 1):
        if not isinstance(case, dict):
            raise VerifyError(f"cases.yaml 第 {idx} 条不是映射")
        name = str(case.get("name") or f"第 {idx} 条")
        kind = str(case.get("kind") or "tool")
        if kind not in ("tool", "hook"):
            raise VerifyError(f"用例「{name}」kind 只能是 tool 或 hook，当前是 {kind!r}")
        if kind == "tool" and not case.get("tool"):
            raise VerifyError(f"用例「{name}」缺 tool")
        if kind == "hook":
            event = str(case.get("event") or "")
            if event not in HOOK_EVENTS:
                raise VerifyError(f"用例「{name}」event 必须是 {' / '.join(HOOK_EVENTS)}，当前是 {event!r}")
        expect = case.get("expect")
        common = {"throw", "contains", "not_contains", "eq"}
        keys = common | ({"decision", "reason_contains"} if kind == "hook" else {"code"})
        if not isinstance(expect, dict) or not expect or set(expect) - keys:
            raise VerifyError(f"用例「{name}」缺少有效断言或存在未知断言")
        if "eq" in expect and not isinstance(expect["eq"], dict):
            raise VerifyError(f"用例「{name}」eq 必须为映射")
        case = dict(case)
        case["kind"] = kind
        cases.append(case)
    return cases


def load_cases(cases_path: Path) -> List[dict]:
    return _load_cases(Path(cases_path))


def _serialize(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def _judge(case: dict, result: dict) -> Tuple[bool, str]:
    """返回 (ok, 失败原因)。"""
    expect = case.get("expect") or {}
    kind = case.get("kind") or "tool"

    error = result.get("error")
    if error is not None:
        if expect.get("throw"):
            return True, f"按预期抛出: {error}"
        return False, f"执行抛错: {error}"
    if expect.get("throw"):
        return False, "期望抛错但正常返回"

    value = result.get("value")
    if value is None:
        return False, "无返回值"

    if not isinstance(value, dict):
        return False, "期望对象返回值"
    if kind == "hook":
        decision = value.get("decision")
        if "decision" in expect and decision != expect["decision"]:
            return False, f"decision={decision!r}，期望 {expect['decision']!r}"
        reason = str(value.get("reason") or "")
        dump = _serialize(value)
        for sub in expect.get("reason_contains") or []:
            s = str(sub)
            if s not in reason and s not in dump:
                return False, f"reason 缺少 {s!r}"
    else:
        if "code" in expect and value.get("code") != expect["code"]:
            return False, f"code={value.get('code')!r}，期望 {expect['code']!r}"

    dump = _serialize(value)
    for sub in expect.get("contains") or []:
        s = str(sub)
        if s not in dump:
            return False, f"结果缺少 {s!r}"
    for sub in expect.get("not_contains") or []:
        s = str(sub)
        if s in dump:
            return False, f"结果不应包含 {s!r}"
    for k, v in (expect.get("eq") or {}).items():
        if value.get(k) != v:
            return False, f"{k}={value.get(k)!r}，期望 {v!r}"
    return True, ""


def _default_config(preset_dir: Path) -> dict:
    cfg_path = Path(preset_dir) / "guard-config.json"
    if cfg_path.is_file():
        try:
            return {"rules": json.loads(cfg_path.read_text(encoding="utf-8"))}
        except (json.JSONDecodeError, UnicodeDecodeError):
            return {"rules": None}
    return {"rules": None}


def run_verify(
    preset_dir: Path,
    cases_path: Optional[Path] = None,
    tool_index: str = "index.js",
    timeout: int = 120,
    disabled: Sequence[str] = (),
) -> List[CaseResult]:
    preset_dir = Path(preset_dir).expanduser()
    if cases_path is None:
        cases_path = preset_dir / "cases.yaml"
    cases_path = Path(cases_path).resolve()
    if not cases_path.is_file():
        raise VerifyError(f"找不到 {cases_path}（每条用例需标 spec: Pxx）")
    cases = _load_cases(cases_path)

    plugins = discover_plugins(preset_dir, tool_index=tool_index)
    if not plugins:
        raise VerifyError(f"找不到可测的本地插件（{tool_index} 或 patch 里的 ./xxx.js）")

    node = shutil.which("node")
    if not node:
        raise VerifyError("未找到 node，L2 需要它直跑插件（dsh 本身也依赖 Node）")

    tmp = Path(tempfile.mkdtemp(prefix="auto-maker-verify-"))
    try:
        manifest_path = tmp / "manifest.json"
        manifest_path.write_text(
            json.dumps(
                {
                    "plugins": [{"id": p.id, "path": str(p.path)} for p in plugins],
                    "config": _default_config(preset_dir),
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        harness_path = tmp / "harness.mjs"
        harness_path.write_text(HARNESS, encoding="utf-8")
        cases_json = tmp / "cases.json"
        payload = [
            {
                "name": c.get("name") or f"case-{i}",
                "kind": c.get("kind") or "tool",
                "tool": c.get("tool"),
                "event": c.get("event"),
                "args": c.get("args") or {},
                "config": c.get("config"),
                "timeoutSec": c.get("timeoutSec"),
            }
            for i, c in enumerate(cases, 1)
        ]
        cases_json.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        disabled_json = tmp / "disabled.json"
        disabled_json.write_text(json.dumps(list(disabled), ensure_ascii=False), encoding="utf-8")

        proc = subprocess.run(
            [node, str(harness_path), str(manifest_path), str(cases_json), str(disabled_json)],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            cwd=str(tmp),
        )
        if proc.returncode != 0:
            raise VerifyError(f"node 执行失败（exit {proc.returncode}）：\n{proc.stderr.strip()}")
        try:
            raw_results = json.loads(proc.stdout.strip())
        except json.JSONDecodeError:
            raise VerifyError(f"无法解析 node 输出：\n{proc.stdout[:500]}")
    except subprocess.TimeoutExpired:
        raise VerifyError(f"整体超时（>{timeout}s），先单独跑慢用例排查")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    results: List[CaseResult] = []
    if not isinstance(raw_results, list) or len(raw_results) != len(cases):
        raise VerifyError("实际结果条数与用例不符")
    for case, raw in zip(cases, raw_results):
        ok, detail = _judge(case, raw)
        results.append(
            CaseResult(
                name=str(case.get("name") or raw.get("name") or "?"),
                tool=str(case.get("tool") or ""),
                spec=str(case.get("spec") or ""),
                ok=ok,
                detail=detail,
                kind=str(case.get("kind") or "tool"),
                acceptance=str(case.get("acceptance") or ""),
            )
        )
    return results


def format_results(results: List[CaseResult]) -> str:
    lines = []
    for r in results:
        spec = f" [{r.spec}]" if r.spec else ""
        acc = f" {r.acceptance}" if r.acceptance else ""
        target = r.tool or ("hook" if r.kind == "hook" else "?")
        line = f"  {'✅' if r.ok else '✗'} {r.name} ({target}){spec}{acc}"
        if not r.ok:
            line += f" —— {r.detail}"
        lines.append(line)
    passed = sum(1 for r in results if r.ok)
    total = len(results)
    lines.append(f"  —— {passed}/{total} 通过")
    failed_specs = sorted({r.spec for r in results if not r.ok and r.spec})
    if failed_specs:
        lines.append(f"  → 失败归因: {', '.join(failed_specs)} —— 先改 SPEC.md 对应 P 项并升版本，再重新生成产物")
    return "\n".join(lines)