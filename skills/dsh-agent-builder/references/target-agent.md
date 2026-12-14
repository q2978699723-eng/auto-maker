# Agent 目标：从 50 项定义到插件包

> `auto-maker` 支持两个目标运行时：
> - `dsh`（默认）：preset（`package.json` + `cordis.patch.yml` + `index.js`）
> - `agent`：插件包（`plugin.yaml` + `__init__.py` + `SKILL.md`）
>
> 方法论相同（50 项定义、七个决策组、证据纪律、三级验收），产物与门禁不同。
> **六层模型见 [`agent-six-layers.md`](agent-six-layers.md)：插件只是第 4 层，交付必须写清另外五层。**

## 1. 什么时候选 agent 目标

- 运行环境是插件式 agent 运行时（Python，插件目录 + 工具注册）；
- 能力要落在插件/技能/配置上；
- 需要 `pre_tool_call` 的 block/approve/modify、`ctx.register_tool`、定时任务。

## 2. 七个决策组 → 产物

| 决策组 | 产物 | 落点 |
|---|---|---|
| 1 目标与范围 | 人设、边界 | 运行时 home 的 `SOUL.md` |
| 2 用户与入口 | 平台启用、渠道 | 运行时配置 |
| 3 知识与流程 | 技能 SOP | 插件内 `skills/<name>/SKILL.md` |
| 4 工具与数据 | 插件工具 | `tools.py` + `ctx.register_tool` |
| 5 权限与审批 | `pre_tool_call` 策略 | `guard.py` 返回 `block` / `approve` / `modify` |
| 6 失败与兜底 | 重试/降级/接管 | 插件内实现 + 澄清工具 + 定时任务失败投递 |
| 7 验收与指标 | 用例/门禁 | `tests/` + `cases.yaml` + `auto-maker verify --target agent` |

## 3. 产物结构

```
<agent-id>_agent/
├── plugin.yaml          # name / version / provides_tools / provides_hooks / # spec-version
├── __init__.py          # register(ctx)，只用公开 API
├── tools.py             # 工具实现；handler 必须返回 JSON 字符串
├── guard.py             # pre_tool_call 策略（可选）
├── skills/<id>-sop/SKILL.md
├── tests/test_tools.py  # 假 ctx 冒烟
├── cases.yaml           # 用例设计，实际执行需转为 tests 下的测试
└── README.md
```

## 4. 工程约束（lint 只检查部分结构，其他逐项复核）

1. **只用 `ctx` API**：`register_tool` / `register_hook` / `register_skill` / `register_cli_command`。
   禁止 import 运行时内核模块。
2. **handler 返回 JSON 字符串**，不是 dict；本地 `_json()` 助手也算，只要最终调用 `json.dumps`。
3. **schema 必须是对象**：`name` / `description` / `parameters`（JSON Schema dict）。
4. **toolset 不能为空**；插件工具集自动发现，用户在运行时工具开关里勾选。
5. **凭证走 `requires_env`**；探测走 `check_fn`，不要在 import 时读环境变量。
6. **guard 返回 directive**：`{"action": "block"|"approve"|"modify", ...}` 或 `None`（纯放行）。
7. **版本戳**：`plugin.yaml` 顶部 `# spec-version: vX.Y`，与 SPEC 一致。
8. **有副作用/联网的工具加 `"smoke": False`**：`verify` 冒烟会跳过，避免真跑测试或写文件。

实测坑与写法见 [`agent-lessons.md`](agent-lessons.md)。

## 5. 命令

```bash
auto-maker new <agent-id> --target agent --spec SPEC.md --module tools --module guard
auto-maker lint --target agent <dir>
auto-maker verify --target agent <dir>
auto-maker run --target agent <dir>      # lint + verify（JSON 可选）
```

- `lint`：静态检查（ast + YAML），不执行插件代码；
- `verify`：先 lint，再在子进程里跑工具冒烟；有 `tests/` 时跑 pytest，未安装则用标准库 runner；
- `run`：两者合并的交付门禁。

## 6. 验收阶梯

| 级 | 命令 | 能证明 | 不能证明 |
|---|---|---|---|
| L1 静态 | `auto-maker lint --target agent` | 结构、边界、schema、版本戳 | 任何行为 |
| L2 工具 | `auto-maker verify --target agent` | handler 返回 JSON、冒烟、包内测试 | 真实装配 |
| L2.5 装配 | 安装后在运行时勾选 toolset | 工具对模型可见 | 业务正确 |
| L3 会话 | 真实会话（人工） | 话术、审批卡、记忆、循环上限 | 回归（靠 L2 重跑） |

**「装上了」不等于「验收通过」**；交付时分开列「已证明 / 未证明」。

## 7. 与 DSH 的差异

| 维度 | DSH | Agent |
|---|---|---|
| 产物 | preset（JSON/YAML/JS） | Python 插件包 |
| 工具注册 | preset 插件行 | `ctx.register_tool(...)` |
| 闸门 | `tools/pre-execute` 钩子 | `pre_tool_call` 返回 directive |
| 校验 | `auto-maker lint/verify/probe` | `lint/verify` + 运行时插件校验 |
| 安装 | `plugin_manager install_bundle` | 放到运行时的插件目录 |
| 技能 | dsh skills 目录 | 插件内 `skills/` |

**不要照搬**：DSH 的 `cordis.patch.yml`、`package.json`、`@deepseek-ai/*` import 在 agent 插件里都不存在。

## 8. 常见失败

- `agent-private-import`：handler 里直接 import 内核模块 → 改成通过参数/上下文传入。
- `agent-handler-not-json`：handler 返回 dict → 改成 `json.dumps(...)`。
- `agent-bad-schema`：`parameters` 写成列表 → 改成 JSON Schema 对象。
- `agent-guard-shape`：guard 返回的 dict 缺少 `action` → 补 `{"action": ...}`；纯放行就 `return None`。
- `agent-spec-drift`：改了 SPEC 没升插件版本 → 同步版本戳。