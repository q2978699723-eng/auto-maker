# 产物格式与安装

## 目录结构

```
<workspace>/<agent-id>-preset/
├── SPEC.md           # 50 项定义（与 preset 同目录维护）
├── package.json
├── cordis.patch.yml
├── cases.yaml        # 必须：L2 用例（工具 + 闸门）
├── index.js          # 有 tools 模块时生成
├── guard.js          # 有 guard 模块时生成
├── guard-config.json # 有 guard 模块时生成（词表，运营维护）
├── preset.lock.json  # auto-maker run 通过后写入（哈希回执）
└── acceptance.md/json # auto-maker run 每次生成（验收报告）
```

`<agent-id>` 用英文小写与连字符，和 preset 的 `id` 一致。

## 版本戳（防 SPEC↔产物漂移）

- SPEC.md 头部的「版本 / 日期」：每次改 SPEC 升一位小数（v0.1 → v0.2）
- `cordis.patch.yml` 头部写 `# spec-version: v0.1`，两者必须一致
- `auto-maker lint` 校验一致性：不一致 = SPEC 改了没重新生成（或产物被手改），报错拦截
- `preset.lock.json` 记录 SPEC 与各产物的哈希；`lint` 在 lock 存在时逐文件校验，手改任何产物都会红

## cases.yaml（必须）

每条用例标 `spec: Pxx` 与 `acceptance: Axx`，`auto-maker run` 失败时直接输出归因的 P 项与验收 ID。**工具语义与闸门单测落这里机跑；装配、话术、记忆召回、循环上限仍走 L3 人工**（engineering-execution 的 T01–T12 表已按此拆分）。

```yaml
- name: 查单-手机尾号错误不泄露订单
  tool: lookup_order
  spec: P19
  acceptance: A02
  args: { orderId: 'SO-2026-000123', verify: '0000' }
  expect: { code: VERIFY_FAILED, not_contains: [顺丰速运, 示例甲] }

- name: 闸门-证件类入参被拒
  kind: hook
  event: tools/pre-execute
  spec: P39
  acceptance: A08
  args: { name: lookup_order, arguments: { verify: '身份证' } }
  expect: { decision: deny, reason_contains: [不收集证件] }
```

- `kind`：`tool`（默认）或 `hook`；hook 必须给 `event`（`agent/pre-step` / `tools/pre-execute` / `tools/post-execute`）
- tool `expect`：`code` / `contains[]` / `not_contains[]` / `eq{}` / `throw` / `timeoutSec`（写在用例顶层）
- hook `expect`：`decision`（allow/deny/ask/accept/block/reject/enter/none）/ `reason_contains[]` / `contains[]` / `not_contains[]`
- hook 的 `args` 按事件传：pre-step `{messages}`；pre-execute `{name, arguments}`；post-execute 另加 `{result}`
- `config` 可覆盖 `guard-config.json` 默认值（例如 `{rules: null}` 测 fail-closed）

## preset.lock.json 与验收报告

`auto-maker run` 按顺序执行 lint → verify → probe，**全绿才写 lock**；失败时写 `acceptance.md/json`（结论 `failed`/`blocked`），不覆盖旧 lock。

```json
{
  "tool_version": "3.0.0",
  "spec_version": "0.2",
  "spec_sha256": "…",
  "artifacts": { "cordis.patch.yml": "…", "guard.js": "…" },
  "cases": { "count": 16, "tool": 11, "hook": 5, "sha256": "…" }
}
```

哈希前统一去 BOM、CRLF→LF，所以 Windows 与 CI 结果一致。`preset.lock.json`、`acceptance.*`、`SPEC.md` 不参与 artifacts（SPEC 单独记 `spec_sha256`）。

## guard 词表（guard-config.json）

选了闸门类模块时，词表用 JSON（插件是纯 JS，Node 原生 `JSON.parse`，没有内置 YAML）。路径经插件 config 注入 home 目录，**运营直接改词表文件：不动 preset、不升 spec-version**；改 guard.js 里的规则逻辑才升版本。每张表必须有维护人与复查日期（P50）。

```json
{
  "maintainer": "（维护人）",
  "review_date": "2027-02-01",
  "input_blocklist": ["身份证", "银行卡号", "支付密码", "短信验证码"],
  "output_rules": ["1[3-9]\\d{9}"],
  "escalate_triggers": ["投诉", "12315", "法律"],
  "audit": { "enabled": true, "retention": "与 P26 对齐" }
}
```

`output_rules` 是正则字符串列表：命中即把匹配段替换为 `[已脱敏]` 并返回 `accept(content)`。工具层配置缺失时 `guard.js` **fail-closed**（一律 deny）；入口层是软约束，配置缺失不误伤正常对话。`auto-maker verify` 会给每个 hook 用例注入 `config.rules`，无需真实 home 路径。

事件挂点与 Decision 类型（`agent/pre-step` / `tools/pre-execute` / `tools/post-execute`，已源码核对 2026-11-25）见 `references/hooks-reference.md`；闸门写法与用例见 `references/engineering-execution.md`。**文本输出级在当前运行时没有拦截瀑布**——输出拦截只落工具结果级，纯文本承诺词靠 persona（软）+ L3 抽查，SPEC 必须写明此边界（P39）。

## ARCHITECTURE.md（架构视图，从插件行机械推导）

**SPEC 是事实来源，架构图是投影**：从模块选择表 + `cordis.patch.yml` 插件行推导，不是自由发挥——图里每个节点必须能指到 preset 里对应的插件行或 SPEC 里的项；**没挂的模块不画**，SPEC 声称了但没装配的能力**在图下标注为差异项**。头部写「依据 SPEC vX.Y 生成」。三张图：

1. **组件图**（mermaid flowchart）：用户 → 运行时会话 → preset 插件行（persona / 记忆 / 工具 / 闸门…）→ 外部系统；写操作工具连「人工确认」节点（P21）
2. **请求生命周期时序图**（mermaid sequenceDiagram）：用户 → `agent/pre-step`（选了 guard 才有此泳道）→ 模型 → `tools/pre-execute` → 工具 → `tools/post-execute` → 用户；ask-user 的确认时机按 P21 标注
3. **升级与兜底流程**（mermaid flowchart）：只画 SPEC 定义过的路径（P07 提问 / P21 确认 / 转人工触发与摘要 / P09 失败语义分流）

改 SPEC 升版本后重新生成本文件。

## PRD.md（干系人视图，从 SPEC 推导）

**SPEC 是事实来源，PRD 是投影**：面向业务方与领导的叙事文档，每节末标注对应 P 项，**不引入 SPEC 没有的承诺**。改需求改 SPEC → 升版本 → 重新生成 PRD/ARCHITECTURE，与 preset 一起交付。

```markdown
# <Agent 名称> PRD

依据 SPEC vX.Y 生成（改需求改 SPEC，重新生成本文档）。

## 1. 背景与问题（P01–P02）
## 2. 目标与指标（P49：北极星 + 护栏 + 达标线 + 看数频率与责任人）
## 3. 用户与场景（P01、P05：首批 3–5 个真实任务写成用户故事）
## 4. 功能需求（按所选模块组织，逐条引用 P 项）
## 5. 边界与不做（P04 + 模块选择表的「不适用」清单）
## 6. 体验与人工兜底（P07 / P21 / P34 + 转人工触发条件）
## 7. 非功能需求（域 9：模型/成本/等待；P47 循环上限 / P48 大结果）
## 8. 风险与依赖（P38 阻断项 + SPEC「未证明」清单引用）
## 9. 上线与验收（三级验证阶梯 + SPEC 验收记录引用）
```

## package.json

纯组合包（只挂内置插件，不写代码）：

```json
{
  "name": "@local/dsh-agent-<agent-id>",
  "version": "1.0.0",
  "private": true,
  "type": "module",
  "dsh": { "bundle": { "patch": "./cordis.patch.yml" } }
}
```

含自定义工具时加 `"exports": { ".": "./index.js" }`；有 `guard.js` 时再加 `"./guard.js": "./guard.js"`。

## cordis.patch.yml（核心）

```yaml
- insert:
    - id: preset-<agent-id>
      name: '@deepseek-ai/dsh-agent-preset'
      config:
        id: <agent-id>
        name: 售后助手
        description: 处理电商售后咨询，查询订单与政策，超阈值转人工。
        order: 20
        plugins:
          - id: persona
            name: '@deepseek-ai/dsh-persona'
            config:
              prefix: |
                你是 <品牌> 的售后客服助手。……
                ## 可以
                - ……
                ## 不可以
                - ……
                ## 转人工
                - ……
          - id: agent-instructions
            name: '@deepseek-ai/dsh-agent-instructions'
            config:
              maxBytes: 32768
          - id: tool-ask-user
            name: '@deepseek-ai/dsh-tool-ask-user'
          - id: memory
            name: '@deepseek-ai/dsh-mcp-client'
            config:
              serverName: memory
              transport: stdio
              command: npx
              args: ['-y', '@modelcontextprotocol/server-memory@2026.7.4']
              env:
                MEMORY_FILE_PATH: !!js (process.env.USERPROFILE || process.env.HOME) + '/.dsh-memory.jsonl'
```

要点：
- 行 `id` 在整棵树里唯一；`preset-<id>` 是约定。
- `config.plugins` 里的顺序就是加载顺序。
- 需要分组隔离服务时用 `name: cordis:group` + `group: true` + `isolate`，一般场景不需要。
- `!!js` 表达式只在 `config` 或 `disabled` 里用。

## 自定义工具（index.js）

只在业务动作没有现成接口时才写。

> **重要：profile 里的插件无法 `import '@deepseek-ai/dsh-tools'`。** 该包只在运行时安装目录里，profile 的 `node_modules` 解析不到，用 `defineTool` 会报 `ERR_MODULE_NOT_FOUND`。**不要 import 任何 `@deepseek-ai/*` 包**，直接传普通对象给 `ctx.tools.register()`——已在本机实测通过。

```js
export const name = 'agent-tools'
export const inject = ['tools']

export function apply(ctx) {
  ctx.tools.register({
    name: 'lookup_order',
    description: '按订单号查询订单状态与物流节点。只读，不修改任何数据。',
    parameters: {
      type: 'object',
      properties: {
        orderId: { type: 'string', description: '订单号，形如 SO-2026-000123' },
      },
      required: ['orderId'],
      additionalProperties: false,
    },
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        properties: {
          status: { type: 'string' },
          carrier: { type: 'string' },
          tracking: { type: 'string' },
          updatedAt: { type: 'string' },
        },
      },
      render: (_args, value) => [{ type: 'text', text: JSON.stringify(value) }],
    },
    async execute({ orderId }) {
      const res = await fetch(`https://api.example.com/orders/${encodeURIComponent(orderId)}`)
      if (!res.ok) throw new Error(`订单查询失败: HTTP ${res.status}`)
      const data = await res.json()
      return {
        status: String(data.status ?? ''),
        carrier: String(data.carrier ?? ''),
        tracking: String(data.tracking ?? ''),
        updatedAt: String(data.updatedAt ?? ''),
      }
    },
  })
}
```

要点：
- `parameters` 是**标准 JSON Schema**（`type: 'object'` + `properties` + `required` 数组），不是 `defineTool` 的属性简写。
- `output.schema` 与 `output.render` 都是必填；`render` 返回内容块数组，最常用 `{ type: 'text', text }`。
- `execute` 的返回值必须符合 `output.schema`。
- 只读工具不要顺手写副作用；写操作要单独一个工具，命名里体现（如 `create_ticket`）。

挂载时用包内的 index.js：

```yaml
- id: agent-tools
  name: './index.js'
  inject: ['tools']
```

`name` 以 `.` 开头即按相对 `cordis.patch.yml` 的路径解析。含自定义工具的包，`package.json` 里加 `"exports": { ".": "./index.js" }`；有 `guard.js` 时同时加 `"./guard.js": "./guard.js"`。

## 安装前：一条命令跑完 L1 + L2 + 承重

```
auto-maker run <preset目录>       # lint → verify（tool+hook）→ probe → lock + acceptance
auto-maker verify <preset目录>    # 只跑用例（排查用）
auto-maker probe <preset目录>     # 只跑承重检查（排查用）
```

全绿才安装；`run` 失败会输出归因的 P 项与验收 ID——先改 SPEC 对应项并升版本，再重新生成，不要只手改工具代码。`probe` 会逐个禁用本地插件重跑：某插件禁用后没有任何用例变红 = 惰性配置，不许写「已证明」。

## 安装

用 `plugin_manager` 的 `install_bundle`，`target` 是这个目录的**绝对路径**：

```
install_bundle { target: "<workspace>/<agent-id>-preset" }
```

读返回：
- `application: applied` → 已生效
- `warnings` 非空 → 逐条修
- `application: failed` → 看 `diagnostic`，修同一个目录重装，不要新建第二个目录

## 验证（L3，人工，一次）

1. 新会话 → preset 选择器里应出现 `name` 指定的名字。
2. 选它，问一个真实业务问题，确认：
   - 工具被调用（而不是凭空回答）
   - 越界问题被正确拒答或转人工
   - 记忆写入后，**另一个新会话**能召回
3. 已有会话不会自动切换 preset。

L3 只验 L2 覆盖不到的部分（话术、编排、确认卡、记忆召回、闸门行为）；工具语义靠 `auto-maker verify` 重跑，不靠人工。

## 更新（迭代走闭环）

任何失败先归因到 P 项：**改 SPEC.md 对应 P 项并升版本 → 重新生成产物（spec-version 同步）→ `auto-maker run` 重跑 → 只复验受影响的 L3 项**。

改同一个目录的文件，重新 `install_bundle` 同一路径。不要改 profile 的 `package.json` 或 `cordis.patch.yml`——安装器负责这些。禁止跳过 SPEC 直接手改产物——lint 的版本戳与 `preset.lock.json` 哈希会拦。
