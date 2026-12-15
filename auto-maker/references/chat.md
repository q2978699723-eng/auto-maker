# 本地对话交付

仅用于明确要求独立轻量示例的用户。默认 Agent 走[原生工程](full-project.md)。本示例的工具、模型协议和历史记录独立于 OpenHarness。先提交计划并取得同意。

1. 在空的业务工作目录创建 source/team_agent，复制[对话程序](../assets/chat/chat.py)为 source/team_agent/chat.py，按已确认范围开发。保留用户已有文件。示例依赖 Python 3.10+ 和 sqlite3。
2. 按 [定义协议](build.md) 将业务角色、输入、执行步骤、范围及三个验收用例写入 source/team_agent/agent.json，省略 resources。把新增文件、脚本改动和验收关联到实际任务。按产品要求直接改执行工具和业务约束，测试越界和失败。指令中的限制只提供模型指导，需要硬性限制的行为必须在脚本内实现。
3. 运行以下命令。$root 是本 Skill 根目录，$p 是业务工程绝对路径，$dist 是本次新输出目录。打包器只提取业务说明、独立对话脚本。增加依赖须同步更新清单、安装和验证。

```powershell
$src = Join-Path $p 'source'
pwsh -NoProfile -File (Join-Path $root 'scripts/Build-Skill.ps1') -Spec (Join-Path $src 'team_agent/agent.json') -AgentSource $src -OutDir $dist
if ($LASTEXITCODE) { throw '业务包构建失败' }
```

4. 安装到独立目录，验证生成的业务包。Codex 用自己的模型通过 --local 访问同一工作区。终端运行 chat.py --configure，输入兼容 Chat Completions 的 API 基址和支持函数调用的模型 ID，之后运行 chat.py 并在终端隐藏输入密钥。密钥仅留在本次进程。每人数据保存在 ~/.local/state/business-skills/业务名 中。按使用者授权处理发往模型的内容。不要把密钥交给 Codex 或写进打包目录。
5. 用实际目标模型验证读文件、写结果、重新启动后偏好与回溯、重名和越界拒绝。检查真实输出文件和回执。复核三条业务用例、部署范围、版本和恢复路径。模拟接口只证明协议和本地行为。验收通过后把同一个已验收的业务 ZIP 及其散列交给团队，每人运行 install.ps1，已有旧版加 -Upgrade。按授权范围执行安装，记录版本、目标和检查结果。

独立终端启动支持 --ask 单次提问或持续对话。使用 /remember 内容 保存偏好，/memory 查看，/new 新任务，/history 回溯，/forget 删除偏好。--session 名称 恢复同名任务，--history 显示最近 100 条。/forget 不清除以往对话。回溯记录包含操作时间、会话号、动作、结果及新文件散列。历史与偏好明文保存在本机个人目录。
