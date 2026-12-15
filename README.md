# Auto Maker 5.0.0

用 Codex 把业务 SPEC、SOP 或 50 项产品定义变成可交付的 Agent。默认以 [OpenHarness v0.1.9](https://github.com/HKUDS/OpenHarness/releases/tag/v0.1.9) 为基线，保留原生安装、模型向导、交互终端、会话和权限控制。先看差异计划，确认后再开发。

[新主机安装指南](新主机快速安装指南.md) · [工程流程](auto-maker/references/full-project.md) · [50 项源码索引](auto-maker/references/host-map.tsv) · [English](README.en.md)

## 安装 Auto Maker

推荐从 [GitHub Releases](https://github.com/q2978699723-eng/auto-maker/releases) 选择 v5.0.0 的 auto-maker-5.0.0.zip 和同名 .sha256。也可以在 PowerShell 7 直接从 main 构建。需要 Git、Python 3.10+ 和网络。首次取回固定提交的所有 452 个文件，构建前校验整棵 Git 树。

```powershell
git clone --depth 1 https://github.com/q2978699723-eng/auto-maker.git auto-maker-v5
if ($LASTEXITCODE) { throw '请使用新的目录名' }
Set-Location auto-maker-v5
python -B scripts/restore_snapshot.py
if ($LASTEXITCODE) { throw '源码校验失败' }
python -B scripts/release.py dist
if ($LASTEXITCODE) { throw '打包失败' }
Expand-Archive ./dist/auto-maker-5.0.0.zip ./package
pwsh -NoProfile -File ./package/install.ps1
pwsh -NoProfile -File ./package/install.ps1 -Verify
```

macOS 上可用 python3 替换 python。升级已安装的旧版时给安装命令追加 -Upgrade。安装 Skill 不会修改现有 Agent、模型凭据或会话。源码仓库中的 ZIP 由构建步骤生成，发布包已内置全量源码。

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
python -B tests/check_release.py dist/auto-maker-5.0.0.zip
python -B tests/check_source.py dist/auto-maker-5.0.0.zip
```

[整包回归](tests/check_source.py)在临时项目验证确认、变更范围、旧证据失效、真实 wheel 构建和命令入口。[工具回归](tests/check_loop.py)使用模拟模型与真实工具，覆盖拒绝、失败、修改、回读和复测。用户的真实 API、终端交互、业务连接和最终成功率仍需单独验证。

## 目录与兼容性

- `auto-maker/` 是 Skill 运行源。`scripts/` 是构建器维护脚本。`tests/` 是开发测试。`manifest.json` 在构建时生成。
- `compat/v4/` 存放旧业务内核及其许可，仅供旧项目维护，不进入 v5 发布包。不要用旧宿主工程直接覆盖新源码，保留原件、重新匹配 SPEC 并迁移已确认的差异。
- `examples/` 是脱敏示例。`team-notes` 是独立受限文本助手示例。`src/auto_maker/` 和 `skills/dsh-agent-builder/` 保留已有可选 CLI 与 DSH 工作流。
