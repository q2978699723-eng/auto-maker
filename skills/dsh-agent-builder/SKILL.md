---
name: dsh-agent-builder
description: 根据业务需求或 SPEC 设计、生成和验收 DeepSeek Harness（DSH）preset 或带 plugin.yaml、pre_tool_call 的 Python Agent 插件。仅针对这两类运行时，制作在 Codex 内直接调用的业务 Skill 请使用 Codex 构建流程。
---

# DSH 与 Python 插件兼容入口

只在用户指定对应运行时或已有项目明确采用其格式时使用。先看现有定义、版本和本地改动，不把插件安装等同于业务验收。

## 从需求到定义

- 访谈模式先澄清谁用、完成什么任务、预期结果、权限和兜底。用 [模块目录](references/module-catalog.md) 裁剪相关域，一轮讨论一个域，以开放式业务问题为主。用户给出定义时直接扫描缺口，只追问阻塞项。
- 先用 [SPEC 模板](references/spec-template.md) 固化已知与待决定内容。按 [六层职责](references/agent-six-layers.md) 记录入口、内核、平台、扩展、质量和文档。区分用户明确、源码核对、本次体验、工程推断和待决定，逐域确认后更新。用 [50 项定义](references/definition-50.md) 检查所选模块。复杂治理才看 [设计对照](references/mature-agent-teardown.md)，不得将其他系统经验当作当前宿主能力。
- 只读问答先选最少模块。外部用户默认不开放终端、文件写入和联网。资金、个人信息及不可撤回动作明确人工终审和工具侧拦截。未接入的外部服务不得默认放行。

## 按目标构建

运行 CLI 需本项目配套的 auto-maker-skill Python 包，先用 `auto-maker --version` 检查。未安装则根据参考文档交付源文件并说明缺失的验证。只在隔离环境执行已审阅的可信插件代码。

- DSH 使用 `auto-maker new service-desk --spec SPEC.md --module tools --module guard` 一类命令，按业务替换名称和模块。按 [产物格式](references/preset-format.md) 与 [模块地图](references/module-map.md) 生成包、带版本戳的补丁、PRD、实际装配架构图和可追溯的用例。写工具和闸门时看 [工程手册](references/engineering-execution.md) 和 [事件契约](references/hooks-reference.md)。不要直接导入宿主私有包。核对当前版本、工具参数、output.schema、render、失败方向、重试上限和脱敏。
- Python 使用 `auto-maker new service-desk --target agent --spec SPEC.md --module tools`。参考 [插件约定](references/target-agent.md) 和 [实测经验](references/agent-lessons.md)。只用公开 ctx 注册接口，副作用工具标记 smoke 为 false，另写隔离测试。两类脚手架中的演示数据都需替换为用户的业务逻辑。

## 验收和升级

DSH 可用 `auto-maker demo` 在空目录体验。对成品运行 `auto-maker run 产物目录`，检查 lint、工具和 hook 用例、禁用插件对照、哈希和验收记录。Python 加 `--target agent`，检查静态结果、冒烟和实际收集的测试；其 cases.yaml 是用例设计，未自动执行。未通过、未执行项分别记录。改定义要升版本并同步配置戳，复跑受影响用例。

只有用户要求安装且目标可用时执行。DSH 通过 plugin_manager 的 install_bundle 使用包目录绝对路径，检查 application 为 applied 并处理警告。Python 按实际宿主的插件目录和工具授权方式安装。新会话验收话术、权限、转人工、记忆及停止条件，已证明和未证明分列。
