# Auto Maker

把业务 SPEC、SOP 或 50 项产品定义变成可交付的 Agent。

## 安装 Auto Maker

推荐从 [GitHub Releases](https://github.com/q2978699723-eng/auto-maker/releases) 选择 v5.2.1 的 auto-maker-5.2.1.zip 和同名 .sha256。也可以在 PowerShell 7 直接从 main 构建。需要 Git、Python 3.10+ 和网络。首次取回固定提交的所有 452 个文件，构建前校验整棵 Git 树。

```powershell
git clone --depth 1 https://github.com/q2978699723-eng/auto-maker.git auto-maker-v5
if ($LASTEXITCODE) { throw '请使用新的目录名' }
Set-Location auto-maker-v5
python -B scripts/restore_snapshot.py
if ($LASTEXITCODE) { throw '源码校验失败' }
python -B scripts/release.py dist
if ($LASTEXITCODE) { throw '打包失败' }
Expand-Archive ./dist/auto-maker-5.2.1.zip ./package
pwsh -NoProfile -File ./package/install.ps1
pwsh -NoProfile -File ./package/install.ps1 -Verify
```

macOS 上可用 python3 替换 python。升级已安装的旧版时给安装命令追加 -Upgrade。安装 Skill 不会修改现有 Agent、模型凭据或会话。源码仓库中的 ZIP 由构建步骤生成，发布包已内置全量源码。

## 5.2 的验收变化

5.2.1 修复原生终端看不到模型限流原因的问题。保留限流、认证、网络和超时类别，隐藏服务端错误原文。

确认前根据 SPEC、50 项定义和源码设计正常与异常用例。确认后在新项目应用执行回执改动，保留原生终端。预览和导出都会安装候选 wheel，回放真实引擎、文件工具和非交互命令行。审批拒绝、工具超时、空搜索、无调用和只读都不能证明写入。复用、配置及改码用例都要独立检查正常结果和故障兜底。回放使用模拟模型，实际服务仍需联调。完整步骤见[工程流程](auto-maker/references/full-project.md)。

## 已有项目

使用[工程流程](auto-maker/references/full-project.md)中的 review 检查旧计划、范围和实际交付 ZIP。先分任务开发、测试，使用 preview 生成试用包。对复用、改码和配置的业务用例运行 accept，在候选 wheel 验收通过后才能正式导出。平台、终端和安装方式变化不自动减少业务要求。5.0 和 5.1 项目在独立目录迁移，保留原始文件，旧测试证据需重跑。

## 第一次使用

在 Codex 新对话中输入

> $auto-maker 阅读当前项目的 SPEC.md。先对照 OpenHarness 确认哪些功能原生支持、哪些只需配置、哪些需要改源码。保持原生终端。提交改动文件、依赖、验收和回退计划，等我确认再执行。

例如，要求在写入库存前按门店和商品确认权限时，先查看原生工具注册、权限检查、业务执行端和回执。只修改有差距的部分，用不同门店的测试账号验证拒绝和允许路径。用户不需要填写代码路径。

1. Codex 负责解释需求、审阅源码、形成计划和执行获准的实现。脚本负责校验文件、范围、测试状态与交付物。填完 CSV 不会在后台自动执行。
2. 计划包含 P01–P50 的复用、配置、改动、排除和未决项。摘要关联 SPEC、任务和验收条件。待确认项阻止实施，方案变化须重新确认。
3. 对变更版本交付完整源码 ZIP、差异、测试记录和部署 ZIP。部署 ZIP 内含独立 wheel、SHA-256 和安装说明。每人用自己的虚拟环境和模型配置。没有要求更换客户端时使用 oh setup 和 oh，Windows PowerShell 用 openh setup 和 openh。
4. 业务验收要验证实际对象和回执，不能单凭模型回答或进程退出码判断。构建器不会替用户开通服务、发送业务数据或自动上线。

## 开发和验证

在独立的 Python 3.12 虚拟环境中执行以下命令。PowerShell 7 需在 PATH 中。原生 TUI 另需 Node.js 和 npm。上游提交为 `a0f8552c69d6d0b25d613af288823212a8b6b59a`。构建时可用 `python scripts/restore_snapshot.py --archive 文件路径` 读取该提交的 GitHub codeload 归档。内置 MIT 许可保留在上游源码中。

```sh
python -m pip install hatchling "openharness-ai==0.1.9" pytest pytest-asyncio PyYAML
python -B scripts/restore_snapshot.py
python -B scripts/check_git_tree.py auto-maker/assets/openharness-0.1.9.zip
python -B scripts/release.py dist
python -B tests/check_release.py dist/auto-maker-5.2.1.zip
python -B tests/check_source.py dist/auto-maker-5.2.1.zip
```

[整包回归](tests/check_source.py)在临时项目验证确认、变更范围、旧证据失效、真实 wheel 构建和命令入口。[工具回归](tests/check_loop.py)使用模拟模型与真实工具，覆盖拒绝、失败、修改、回读和复测。用户的真实 API、终端交互、业务连接和最终成功率仍需单独验证。

## 仓库结构

- auto-maker/ 包含唯一的 Skill、工程驱动、源码索引和运行资源。
- scripts/ 用于恢复上游基线、构建和检查发布包。tests/ 仅存本版回归和脱敏用例。
- 发布 ZIP 内置经验证的 452 个上游文件。GitHub 默认源码归档需要先运行 restore_snapshot.py 和 release.py。请勿直接使用尚未构建的源码目录安装。
- [新主机安装](新主机快速安装指南.md) · [工程流程](auto-maker/references/full-project.md) · [English](README.en.md)

既有旧产品保留在历史提交中。当前主线仅维护 Auto Maker。构建器版本与每个业务助手的版本独立。
