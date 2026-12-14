# 售后助手 v2 · 架构视图

依据 SPEC v0.2 生成（改需求改 SPEC → 升版本 → 重新生成本文件）。**按实际装配画**：每个节点都对应 `cordis.patch.yml` 里的插件行或 `index.js` 里的工具注册；没挂的不画。

## 1. 组件图（装了什么）

```mermaid
flowchart LR
  user[买家用户] --> web[DSH Web 会话]
  web --> preset[preset: aftersales-v2]
  subgraph plugins[preset 插件行]
    persona[dsh-persona<br/>售后小帮人设]
    agentsmd[dsh-agent-instructions<br/>AGENTS.md 政策与禁答]
    askuser[dsh-tool-ask-user<br/>澄清/确认]
    tools[index.js<br/>三件业务工具]
    guard[guard.js<br/>入口/工具/结果闸门]
    memory[dsh-mcp-client<br/>记忆服务]
  end
  preset --> plugins
  guard -.->|pre-execute deny| tools
  guard -.->|post-execute 脱敏| tools
  guard --> rules[(~/.dsh/guard/aftersales.json<br/>运营维护词表)]
  tools -->|lookup_order 只读| orders[(订单库 mock)]
  tools -->|query_refund 只读| refunds[(退款单库 mock)]
  tools -->|submit_refund_request 写| queue[(人工审核队列 mock)]
  memory --> memfile[(~/.dsh/agent-memory/aftersales.jsonl)]
```

- 写操作 `submit_refund_request` 的确认靠 persona 复述规则（P21，**模型自觉，无代码闸门**）
- 核验（手机尾号/收件人）在工具内部校验（P19，代码级，越权返回 `VERIFY_FAILED` 不泄露订单）
- 证件/密钥类入参、入口高危请求、结果手机号由 `guard.js` 代码级拦截（P39–P42；配置缺失时工具层 fail-closed）

## 2. 请求生命周期时序图（一单怎么走）

```mermaid
sequenceDiagram
  participant U as 用户
  participant M as 模型(persona)
  participant T as 工具
  U->>M: 订单到哪了
  M->>U: 先要核验信息（手机尾号或收件人）
  U->>M: 尾号 8821
  M->>T: lookup_order(SO-…, 8821)
  T-->>M: OK 订单数据 / VERIFY_FAILED / NOT_FOUND
  M-->>U: 按错误码说话（P13 五态分开）
  Note over U,T: 建退款单前：M 先复述单号/理由/金额，用户同意才调 submit（P21）
  M->>T: submit_refund_request(...)
  T-->>M: OK RF-2026-xxxx（人工审核中）
  M-->>U: 给退款单号 + 「等待人工审批，系统不会自动退款」
```

**已装配**：`guard.js` 提供 `agent/pre-step`（入口否决）、`tools/pre-execute`（证件/密钥入参 deny）、`tools/post-execute`（手机号脱敏）三个注册点，词表在 `guard-config.json`。对应验收 A08–A12 由 `auto-maker verify` 机跑。

**剩余差异项**：建单前的复述确认仍只落在 persona（P21，软约束）；当前运行时没有文本输出级拦截瀑布，结果拦截只到工具结果级（P39 已写明此边界）。

## 3. 升级与兜底流程

```mermaid
flowchart TD
  q{诉求类型}
  q -->|缺订单号/未核验| ask[先提问补全 P07]
  q -->|退换/退款| confirm[复述确认 P21] --> submit[提交人工审核队列]
  q -->|涉钱终局/投诉/12315/两轮未解决| human[输出转人工摘要 → 人工]
  q -->|查不到| nf[NOT_FOUND：请核对单号]
  q -->|系统故障| un[UNAVAILABLE：如实说系统问题]
  q -->|核验不过| vf[VERIFY_FAILED：只说信息对不上，不透露订单]
```

依据：P07（何时问）/ P21（确认）/ P09·P13（失败语义五态）/ 转人工触发条件（persona「转人工」节）。
