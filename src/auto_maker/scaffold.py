"""auto-maker new：从 SPEC.md 按所选模块脚手架 preset 产物目录。

模块即边界：preset 只挂所选模块的插件行；没选的模块模型调不到。
tools / guard 模块生成的是可运行代码与真用例，new 之后 auto-maker run 应当直接全绿。
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import List, Optional, Sequence

SPEC_VERSION_RE = re.compile(r"版本\s*/\s*日期[^：:\n]*[：:]\s*v?(\d+(?:\.\d+)*)")
SPEC_TITLE_RE = re.compile(r"^#\s+(.+?)\s*(?:产品定义)?\s*$", re.MULTILINE)

MODULES = (
    "persona",  # 必选，自动包含
    "tools",
    "ask-user",
    "guard",
    "memory",
    "session-query",
    "knowledge",
    "schedule",
    "subagent",
)
DEFAULT_MODULES = ("persona", "tools")

PACKAGE_JSON = """{
  "name": "@local/dsh-agent-__AGENT_ID__",
  "version": "1.0.0",
  "private": true,
  "type": "module",
__EXPORTS__  "dsh": { "bundle": { "patch": "./cordis.patch.yml" } }
}
"""

EXPORTS_BLOCK = """  "exports": {
    ".": "./index.js"__GUARD_EXPORT__
  },
"""

PATCH_YML = """# spec-version: v__SPEC_VERSION__
# 模块：__MODULE_LIST__（preset 即边界：没挂的调不到；加模块=加插件行+升 spec-version）
# 由 auto-maker new 脚手架生成；persona / 工具 / 记忆按 SPEC.md 逐域填入。
- insert:
    - id: preset-__AGENT_ID__
      name: '@deepseek-ai/dsh-agent-preset'
      config:
        id: __AGENT_ID__
        name: __DISPLAY_NAME__
        description: （一句话，来自 SPEC 的 P02）
        order: 20
        plugins:
          - id: persona
            name: '@deepseek-ai/dsh-persona'
            config:
              prefix: |
                （把所选模块涉及域里「每轮都要生效」的部分写成 persona）
          - id: agent-instructions
            name: '@deepseek-ai/dsh-agent-instructions'
            config:
              maxBytes: 32768
__MODULE_ROWS__"""

TOOLS_ROW = """          # tools 模块：示例工具可运行；替换 execute 里的假数据接真实系统
          - id: agent-tools
            name: ./index.js
            inject: ['tools']
"""

GUARD_ROW = """          # guard 模块（域 11 治理 P39–P50）：入口否决 + 工具入参拦截 + 结果脱敏
          - id: guard
            name: ./guard.js
            inject: ['tools']
            config:
              # 运营改词表只改这个文件，不动 preset、不升 spec-version（P50）
              rulesPath: !!js (process.env.USERPROFILE || process.env.HOME) + '/.dsh/guard/__AGENT_ID__.json'
"""

MODULE_ROWS = {
    "ask-user": (
        "          - id: tool-ask-user\n"
        "            name: '@deepseek-ai/dsh-tool-ask-user'\n"
    ),
    "memory": (
        "          - id: memory\n"
        "            name: '@deepseek-ai/dsh-mcp-client'\n"
        "            config:\n"
        "              serverName: memory\n"
        "              transport: stdio\n"
        "              command: npx\n"
        "              args: ['-y', '@modelcontextprotocol/server-memory@2.2.1']\n"
        "              env:\n"
        "                MEMORY_FILE_PATH: !!js (process.env.USERPROFILE || process.env.HOME) + '/.dsh/agent-memory/__AGENT_ID__.jsonl'\n"
    ),
    "session-query": (
        "          - id: session-query\n"
        "            name: '@deepseek-ai/dsh-tool-session-query'\n"
    ),
    "knowledge": (
        "          - id: tool-skill\n"
        "            name: '@deepseek-ai/dsh-tool-skill'\n"
    ),
    "schedule": (
        "          - id: schedule\n"
        "            name: '@deepseek-ai/dsh-tool-schedule'\n"
    ),
    "subagent": (
        "          - id: tool-subagent\n"
        "            name: '@deepseek-ai/dsh-tool-subagent'\n"
    ),
}

INDEX_JS = """// 由 auto-maker new 生成。替换 RECORDS 与 execute 的取数逻辑即可接真实系统。
export const name = 'tools'
export const inject = ['tools']

const RECORDS = {
  'DEMO-001': { id: 'DEMO-001', status: '已受理', updatedAt: '2026-01-01T00:00:00Z' },
}

const out = (extra = {}) => ({
  type: 'object',
  properties: { ok: { type: 'boolean' }, code: { type: 'string' }, ...extra },
})

export function apply(ctx) {
  ctx.tools.register({
    name: 'lookup_status',
    description: '按单号查状态。只读。返回 code：OK / NOT_FOUND。',
    parameters: {
      type: 'object',
      properties: {
        id: { type: 'string', description: '单号，形如 DEMO-001' },
      },
      required: ['id'],
      additionalProperties: false,
    },
    output: {
      schema: out({ id: { type: 'string' }, status: { type: 'string' } }),
      render: (_a, v) => [{ type: 'text', text: JSON.stringify(v) }],
    },
    async execute({ id }) {
      const key = String(id || '').trim().toUpperCase()
      const row = RECORDS[key]
      if (!row) {
        return { ok: false, code: 'NOT_FOUND', message: '没有查到该单号，请让用户核对。' }
      }
      return { ok: true, code: 'OK', ...row }
    },
  })
}
"""

GUARD_JS = """// 由 auto-maker new 生成。配置优先取 ctx.config.rules（测试注入），否则读 rulesPath。
// 工具层配置缺失时 fail-closed；入口层是软约束，不误伤正常对话。
import { readFileSync } from 'node:fs'

export const name = 'guard'

function loadRules(ctx) {
  const cfg = ctx.config || {}
  if (cfg.rules !== undefined) return cfg.rules || null
  if (!cfg.rulesPath) return null
  try {
    return JSON.parse(readFileSync(cfg.rulesPath, 'utf8'))
  } catch {
    return null
  }
}

function textOf(value) {
  return JSON.stringify(value ?? '')
}

function hits(text, terms) {
  return (terms || []).some((t) => t && text.includes(String(t)))
}

export function apply(ctx) {
  ctx.on('agent/pre-step', async (payload, next) => {
    const rules = loadRules(ctx)
    if (!rules) return next()
    const messages = payload?.messages || []
    const last = messages[messages.length - 1]
    if (!last || last.role !== 'user') return next()
    if (hits(textOf(last.content), rules.input_blocklist)) return { kind: 'reject' }
    return next()
  })

  ctx.on('tools/pre-execute', async (exec, next) => {
    const rules = loadRules(ctx)
    if (!rules) {
      return {
        kind: 'deny',
        reason: '闸门配置不可用，已按 fail-closed 阻断。请联系维护人检查 guard-config.json。',
      }
    }
    if (hits(textOf(exec?.arguments), rules.input_blocklist)) {
      return {
        kind: 'deny',
        reason: '请求含证件/密钥类信息。本 agent 不收集证件信息；请删除后重试，或转人工。',
      }
    }
    return next()
  })

  ctx.on('tools/post-execute', async (exec, result, next) => {
    const rules = loadRules(ctx)
    if (!rules || !result || result.isError) return next()
    let text = textOf(result.value)
    let changed = false
    for (const pattern of rules.output_rules || []) {
      try {
        const re = new RegExp(pattern, 'g')
        if (re.test(text)) {
          changed = true
          text = text.replace(re, '[已脱敏]')
        }
      } catch {
        // 非法正则不阻断调用；由维护人按 P50 复查词表
      }
    }
    if (!changed) return next()
    return { kind: 'accept', content: [{ type: 'text', text }] }
  })
}
"""

GUARD_CONFIG = """{
  "maintainer": "（维护人，P50：无维护人的词表=摆设）",
  "review_date": "（复查日期，P50）",
  "input_blocklist": ["身份证", "银行卡号", "支付密码", "短信验证码"],
  "output_rules": ["1[3-9]\\\\d{9}"],
  "escalate_triggers": [],
  "audit": { "enabled": true, "retention": "与 SPEC P26 对齐" }
}
"""

CASES_HEADER = """# L2 回归用例（auto-maker run <本目录>）
# 每条标 spec: Pxx 与 acceptance: Axx —— 失败时按项归因：先改 SPEC.md（升版本）→ 重新生成 → 重跑。
# tool 用例：tool/args/expect{code/contains/not_contains/eq/throw}
# hook 用例：kind/event/args/expect{decision/reason_contains}
# ---- 自动生成 ----
"""

TOOLS_CASES = """
- name: 工具-正常查询
  tool: lookup_status
  spec: P06
  acceptance: A01
  args: { id: 'DEMO-001' }
  expect: { code: OK, contains: [DEMO-001] }

- name: 工具-查不到
  tool: lookup_status
  spec: P13
  acceptance: A02
  args: { id: 'MISSING' }
  expect: { code: NOT_FOUND }
"""

GUARD_CASES = """
- name: 闸门-证件类入参被拒
  kind: hook
  event: tools/pre-execute
  spec: P39
  acceptance: A03
  args: { name: lookup_status, arguments: { id: '身份证' } }
  expect: { decision: deny, reason_contains: [不收集证件] }

- name: 闸门-正常入参放行
  kind: hook
  event: tools/pre-execute
  spec: P39
  acceptance: A04
  args: { name: lookup_status, arguments: { id: 'DEMO-001' } }
  expect: { decision: allow }

- name: 闸门-配置缺失时 fail-closed
  kind: hook
  event: tools/pre-execute
  spec: P41
  acceptance: A05
  config: { rules: null }
  args: { name: lookup_status, arguments: { id: 'DEMO-001' } }
  expect: { decision: deny, reason_contains: [fail-closed] }
"""


def _normalize_modules(modules: Optional[Sequence[str]]) -> List[str]:
    if not modules:
        modules = list(DEFAULT_MODULES)
    seen: List[str] = []
    for m in modules:
        if m not in MODULES:
            raise SystemExit(f"未知模块: {m!r}，可选：{' / '.join(MODULES)}")
        if m not in seen:
            seen.append(m)
    if "persona" not in seen:
        seen.insert(0, "persona")  # 必选
    return seen


def _apply_tokens(text: str, agent_id: str, display_name: str, spec_version: str, module_list: str) -> str:
    return (
        text.replace("__AGENT_ID__", agent_id)
        .replace("__DISPLAY_NAME__", json.dumps(display_name, ensure_ascii=False))
        .replace("__SPEC_VERSION__", spec_version)
        .replace("__MODULE_LIST__", module_list)
    )


def scaffold_preset(
    agent_id: str,
    spec: Optional[Path],
    out_dir: Path,
    modules: Optional[Sequence[str]] = None,
) -> Path:
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", agent_id):
        raise SystemExit(f"agent-id 只能是小写字母/数字/连字符: {agent_id!r}")

    mods = _normalize_modules(modules)

    spec_version = "0.1"
    display_name = agent_id
    if spec is not None and Path(spec).is_file():
        spec_text = Path(spec).read_text(encoding="utf-8")
        m = SPEC_VERSION_RE.search(spec_text)
        if m:
            spec_version = m.group(1)
        t = SPEC_TITLE_RE.search(spec_text)
        if t:
            display_name = t.group(1).strip()

    out_dir = Path(out_dir).expanduser()
    preset = out_dir / f"{agent_id}-preset"
    if preset.exists():
        raise SystemExit(f"已存在: {preset}（改同一个目录，不要新建第二个）")
    preset.mkdir(parents=True)

    if spec is not None and Path(spec).is_file():
        shutil.copyfile(Path(spec), preset / "SPEC.md")

    has_tools = "tools" in mods
    has_guard = "guard" in mods
    guard_export = ',\n    "./guard.js": "./guard.js"' if has_guard else ""
    exports = EXPORTS_BLOCK.replace("__GUARD_EXPORT__", guard_export) if has_tools else ""
    (preset / "package.json").write_text(
        PACKAGE_JSON.replace("__AGENT_ID__", agent_id).replace("__EXPORTS__", exports),
        encoding="utf-8",
    )

    rows = ""
    if has_tools:
        rows += TOOLS_ROW
    if has_guard:
        rows += GUARD_ROW.replace("__AGENT_ID__", agent_id)
    for m in mods:
        if m in ("persona", "tools", "guard"):
            continue
        rows += MODULE_ROWS[m].replace("__AGENT_ID__", agent_id)

    patch_text = _apply_tokens(PATCH_YML, agent_id, display_name, spec_version, ", ".join(mods))
    (preset / "cordis.patch.yml").write_text(
        patch_text.replace("__MODULE_ROWS__", rows), encoding="utf-8"
    )

    cases = CASES_HEADER
    if has_tools:
        cases += TOOLS_CASES
    if has_guard:
        cases += GUARD_CASES
    (preset / "cases.yaml").write_text(cases, encoding="utf-8")

    if has_tools:
        (preset / "index.js").write_text(INDEX_JS, encoding="utf-8")
    if has_guard:
        (preset / "guard.js").write_text(GUARD_JS, encoding="utf-8")
        (preset / "guard-config.json").write_text(GUARD_CONFIG, encoding="utf-8")
    return preset


def next_steps(preset: Path, spec: Optional[Path]) -> str:
    spec_hint = str(spec) if spec else "SPEC.md"
    return (
        f"已创建: {preset}\n"
        "接下来：\n"
        f"  1. auto-maker run {preset}    # lint + verify + probe，首次应全绿\n"
        f"  2. 按 {spec_hint} 逐域补 persona / 工具 / 知识（skill 会做）\n"
        "  3. 每改一次都重跑 run；改 SPEC 要升版本号\n"
        "  4. 在 dsh Web 会话 plugin_manager install_bundle（target 为绝对路径）做 L3 UAT"
    )