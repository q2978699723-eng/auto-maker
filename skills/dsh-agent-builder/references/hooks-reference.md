# Guard 实现笔记：查证结果 + Claude Code 对照 + guard 配置

**查证状态（2026-11-25，源码核对）**：三个待查证项已全部完成——blobless 克隆 dsh master，读 `docs/subsystems/tools.zh.md`、`core.zh.md`、`llm-streaming.zh.md` 与 `packages/guard/timeout-policy/src/index.ts`。Claude Code 列仍是「本次体验」级（闭源，只见接口行为）；标 ⚠ 的点需在你的 dsh 环境实测后升级标注。

**术语对应**：本文沿用的 G01–G05 为旧版域 11 编号，已并入现行域 11（P39–P50）——输入拦截 G01→P39/P41、输出拦截 G02→P39、工具可靠性 G03→P47、硬升级触发 G04→P40、拦截审计 G05→P50。

## ① 消息级输入/输出 seam

| 方向 | 结论 | 挂点 |
|---|---|---|
| 用户输入 → 模型 | ✅ 存在：**`agent/pre-step`**——"请求推导前唯一的 waterfall"。收到已领取消息批次 `{messages, turn, step, signal}`，返回 `{kind:'reject'}`（不开步骤，用户输入不进模型）或 `{kind:'enter', messages}`（**可改写批次再进入**）。G01 输入拦截的正确挂点 | `ctx.on('agent/pre-step', ...)` |
| 模型文本输出 → 展示 | ❌ **0.2.2 无文本输出拦截瀑布**。`llm/stream` 请求侧深度冻结（观察不可变）；`assistant/message` 是持久事件；模型请求失败可挂 `agent/request-error` 返回 `{kind:'retry'}` 重试 | 无挂点 |
| 工具结果 → 模型/展示 | ✅ `tools/post-execute`（accept/block/替换 content 或 value） | `ctx.on('tools/post-execute', ...)` |

**工程含义**：G01 完全可实现（输入级 + 工具级双挂点）；**G02 的纯文本输出硬拦截在 0.2.2 做不到**——输出拦截落工具结果级（数据大多来自工具，风险面已覆盖），纯文本承诺词靠 persona（软）+ L3 抽查兜底。SPEC 的 G02 必须写清这个边界，不许暗示文本级有代码保证。

## ② 超时 / 重试参数入口

- **超时 = 工具定义字段 `timeoutMs`**（正有限数，注册时校验语义）。执行者是 **`@deepseek-ai/dsh-tool-call-timeout-policy`** 插件，dsh 基础组合包**默认启用、零配置**；超时映射为结构化 `isError` 结果，`error.info.code = 'TOOL_TIMEOUT'`，模型可见明确错误。协作式取消：工具需响应 `exec.signal`，不硬杀（忽略取消的工具可能继续占等待）。
- **重试 = 无内置插件，是 `tools/execute` 包装器模式**（官方注释："Around-dispatch waterfall for timeout, retry, or metrics"）。要重试上限就自写 `ctx.on('tools/execute')` 包装层（G03 落位），或工具内部实现；非幂等工具重试上限必须为 0。
- 相关字段：工具定义另有 `isConcurrencySafe`；审批拒绝结构化错误 `APPROVAL_REJECTED / APPROVAL_CANCELLED / APPROVAL_UNAVAILABLE`。

## ③ pre/post-execute 注册 API

与工具同样的硬约束：preset 纯 JS 插件**不 import 任何 `@deepseek-ai/*`**（`import type` 是 TS 语法，直跑 .js 用不了；dsh 自己的包能这么写是因为它们经过构建）。

```js
export const name = 'agent-guard'
export const inject = ['tools']

export function apply(ctx) {
  // G01 工具级前置：调用前拦截
  ctx.on('tools/pre-execute', async (exec, next) => {
    // 检查 exec（工具名/参数/agent）命中 guard-config 规则时：
    // return { kind: 'deny', reason: '该操作已被业务策略拦截' }   // reason 模型可见
    // return { kind: 'ask', reason: 'audit-reason' }             // 走审批：allowed-once 才执行，否则 APPROVAL_REJECTED
    return next()                                                // 放行
  })

  // G02 工具结果级后置：替换或阻断
  ctx.on('tools/post-execute', async (exec, result, next) => {
    const decision = await next()
    if (decision.kind === 'accept') {
      // 命中 PII / 越界字段时二选一：
      // return { kind: 'accept', content: [{ type: 'text', text: 脱敏文本 }] }   // 替换 content（保留规范值与元数据）
      // return { kind: 'block', feedback: [{ type: 'text', text: '输出包含敏感信息，已拦截' }] }  // 移除值转 isError
    }
    return decision
  })
}
```

**决策类型（源码核对）**

- `PreToolDecision`：`allow` ｜ `deny{reason, info?}` ｜ `cancel`（规范取消，不呈现策略拒绝）｜ `ask{reason?, displayReason?}`。**输入改写被有意排除**（参数已入日志且展示，改写会造成两份事实）——要在入口改写用户消息，用 `agent/pre-step` 的 `enter`。
- `PostToolDecision`：`accept{content? 或 value?, additionalContexts?}` ｜ `block{feedback, info?, additionalContexts?}`。替换 content=展示策略（规范值保留）；要保密必须 block 或替换 value（重校验重算）。`additionalContexts` 可向下一请求注入消息。
- **流水线顺序**：pre-execute 策略 → 单调守卫（deny/abstain）→ 审批（无响应即拒）→ execute 包装（超时/重试）→ 工具体 → fs 写闸（fs 工具）→ post-execute → finalizeContent → `tools/result`（**冻结终态，观察者不可变换**）。
- guard 家族默认包：`dsh-tool-call-timeout-policy`（超时）、`dsh-repeat-tool-reminder`（重复调用提醒），都在基础组合包里，preset 无需挂。

## Claude Code 对照（体验级）

| Claude Code | dsh（源码核对） | guard-config 字段 |
|---|---|---|
| PreToolUse hook（拦截，不改入参） | tools/pre-execute（deny/cancel/**ask 走审批**） | input_blocklist / escalate_triggers（G01/G04） |
| PostToolUse hook（可改写结果） | tools/post-execute（accept/block/替换） | output_rules（G02） |
| 权限三态 allow/ask/deny + settings.json | 插件行白名单 + PreToolDecision 的 ask | module-catalog 组合规则 |
| 沙箱默认，显式越权参数 | dsh-sandbox-policy mode | — |
| AskUserQuestion / Plan Mode | ctx.approval（one-shot，无响应即拒） | escalate_triggers |
| Bash timeout 参数 | 工具定义 `timeoutMs` + timeout-policy 默认包 | 工具表超时列（G03） |
| ——（无对应） | agent/pre-step 可**改写进入模型的消息批次** | input_blocklist（G01 入口级） |

两个 harness 收敛的三条设计原则不变：**保证的行为放 harness**（Claude Code 原话：自动行为需要 hooks，模型偏好无法实现）；**声明式配置与逻辑分离**；**默认拒绝、显式开启**。

## 词表文件：guard-config.json（JSON 而非 YAML）

preset 插件是纯 JS——Node 原生 `JSON.parse` 读 JSON，没有内置 YAML。路径经插件 config 注入：

```yaml
- id: guard
  name: ./guard.js
  inject: ['tools']
  config:
    rulesPath: !!js (process.env.USERPROFILE || process.env.HOME) + '/.dsh/guard/<agent-id>.json'
```

运营直接改 home 下的 json 文件：不动 preset、不升 spec-version；改插件内的规则逻辑才升版本。⚠ 实测项：安装后插件的文件解析路径、guard.js 与 config 的加载顺序，在你的环境跑一遍 `auto-maker verify` 后回填。

## 已核实源（回溯用）

- `docs/subsystems/tools.zh.md`：waterfall 签名、Decision 类型、timeoutMs/isConcurrencySafe、错误码族
- `docs/subsystems/core.zh.md`：agent/pre-step、PreStepDecision、agent/request-error、agent/inbox
- `docs/subsystems/llm-streaming.zh.md`：llm/stream 冻结、agent/request 弃用与模型选择
- `packages/guard/timeout-policy/src/index.ts`：tools/execute 包装器实做范本（写 G03 重试包装层时照抄结构）
