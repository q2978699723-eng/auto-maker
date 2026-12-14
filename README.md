# Auto Maker 4.2.0

默认开发基线是 Hermes Agent v1.0.3 的完整源码树。Codex 负责把业务答案转换成改动，直接编辑工程副本。Python 负责核对上游树、检查任务和变更、执行审阅过的测试命令及导出完整源码。PowerShell 负责安装构建器和独立业务 Skill。

- **安装构建器**　按 [新主机快速安装指南](新主机快速安装指南.md) 操作。解压主发布包后执行 `pwsh -NoProfile -File ./install.ps1`，校验时加 `-Verify`。默认位置为 `$HOME/.agents/skills/auto-maker`。
- **创建助手**　在可写项目里输入“$auto-maker 为运营做一个只用当次粘贴文本生成交班摘要的助手，缺少问题描述先追问，不得外发。生成团队安装包并测试”。先看 SPEC 中的假设和权限，再核对正例、缺参和越界结果。
- **分发**　发送审核过的业务 ZIP，另行提供可信 SHA-256。不要把整个工程、未脱敏资料、备份或工作区发给同事。安装器不会自动发送文件。
- **维护**　保存业务定义和必要脚本，按规则变更重跑用例并更新三段版本。新版运行 `-Upgrade`，可用 `-Rollback` 恢复最近副本，`-Uninstall` 卸载。更详细的故障恢复方法见安装指南。

[4.1 历史完整性与验收](docs/4.1完整源码验收.md)　·　[4.0 工程审查及验收](docs/4.0工程与验收.md)　·　[3.4 产品需求与审查](docs/审查与实施.md)　·　[3.4 测试与验收](docs/测试与验收.md)　·　[English](README.en.md)

## 模型 API 与本地对话

使用 [对话交付协议](auto-maker/references/chat.md) 和 [交班示例](examples/team-notes/agent.json)。在 Codex 中输入“$auto-maker 给运营组创建一个可在本地对话的交班助手，支持文本读取、摘要落盘、记忆和历史回查。接收用户自配模型 API，并交付独立安装包。” [新主机指南](新主机快速安装指南.md) 包含试用命令。

## 从 GitHub 获取与测试

在 [Releases](https://github.com/q2978699723-eng/auto-maker/releases) 下载构建器安装包和同版本 SHA-256。使用本仓库的 scripts/Test-AutoMaker.ps1 可在独立目录安装、校验并创建完整的测试工程。每次分配一个新目录。

从仓库检出后，可在项目根目录执行以下 PowerShell 命令生成安装包。需要联网、Git、PowerShell 7 和 Python 3.10+。首次构建会从官方仓库取回固定版本，校验 31,253 个文件和 Git 根树，再将完整快照嵌入 ZIP。校验值以该次构建随附文件为准。

~~~powershell
python -B scripts/restore_snapshot.py
if ($LASTEXITCODE) { throw '上游源码校验失败' }
python -B scripts/release.py dist
if ($LASTEXITCODE) { throw '打包失败' }
$digest = ((Get-Content ./dist/auto-maker-4.2.0.zip.sha256 -Raw) -split '\s+')[0]
./scripts/Test-AutoMaker.ps1 -Package ./dist/auto-maker-4.2.0.zip -ExpectedSha256 $digest
~~~

## 完整工程，从需求到源码交付

> $auto-maker 请使用内置整仓源码和本项目的 50 项业务答案，按实际变更拆任务，修改长期记忆、后台调度、审批和其他受影响代码，测试并导出全量修改版。保留原有源码路径及许可。

按 [工程协议](auto-maker/references/full-project.md) 执行。[P01–P50 索引](auto-maker/references/host-map.tsv) 给出定位候选，最终改动取决于产品定义。开发者可在源码根目录按下面步骤核对基线并运行隔离样例。初次解压需新的工作目录。路径尽量短。Python 3.14 为样例及完整宿主的目标解释器。

```powershell
$driver = (Resolve-Path './auto-maker/scripts/project.py').Path
$upstream = (Resolve-Path './auto-maker/assets/hermes-agent-1.0.3.zip').Path
$demo = (Resolve-Path './examples/host-policy').Path
$python = (Get-Command python -CommandType Application | Select-Object -First 1).Source
$p = Join-Path $PWD ('demo-' + [guid]::NewGuid().ToString('N').Substring(0,8))
& $python -I -B -X utf8 $driver verify
if ($LASTEXITCODE) { throw '源码包校验失败' }
& $python -I -B -X utf8 $driver init $p
if ($LASTEXITCODE) { throw '初始化失败' }
& $python -I -B -X utf8 (Join-Path $demo 'apply_demo.py') $p
if ($LASTEXITCODE) { throw '演示改动失败' }
& $python -I -B -X utf8 $driver plan $p
& $python -I -B -X utf8 $driver test $p --check policy -- $python -I -B check_policy.py
if ($LASTEXITCODE) { throw '策略测试未通过' }
& $python -I -B -X utf8 $driver test $p --check scope -- $python -I -B (Join-Path $demo 'check_scope.py') $upstream
if ($LASTEXITCODE) { throw '范围核验未通过' }
& $python -I -B -X utf8 $driver export $p --version 1.0.0
```

演示是**限定改动范围的内部示例**，只施加记忆拒绝文案、普通迭代计数器与退避上限三项变化，其他范围明确保持原版本。不会自动用于你的业务。产品内核和客户端的完整安装、凭据和上游测试环境须另行准备。完整源码 ZIP 没有 Codex 安装器。原始快照、安装构建器的 ZIP、改后源码和面向使用者的业务 Skill 有各自用途。

## 仅维护 4.0 本地助手时

填发布 ZIP 随附的 CSV 或直接在 Codex 对话中补齐业务决定。已有手册、旧 SPEC 或表格优先导入。用户只需回答会影响交付的业务问题。全程示例见 [工程模式协议](auto-maker/references/engineering.md)。

> $auto-maker 已有 A 仓到货助手。我要增加一个查询相符笔数的工具，仍然拒绝跨仓。每批调用上限升为 15 次。请直接改实现和用例，测试后给团队包。

原始 [50 项定义](examples/stock-check/requirements.json) 归为 8 项任务。升级 [定义](examples/stock-check-upgrade/requirements.json) 归为 9 项任务。增加 [matched 和对象检查](examples/stock-check-upgrade/actions.py)，注册工具并更新调用上限，保留原计数格式。使用同一批 A 仓应收 20 实收 18、应收 6 实收 6，得到少收 2、相符 1 笔。B 仓调用被拒。示例账号映射仅供本地演示。

以下命令从源码根目录运行。新建独立副本，相同目录已存在时先换一个名字。第二次复制只更新已知输入，版本记录保留在副本。自动执行项目代码前先审阅。

```powershell
$p = Join-Path $PWD ('dist/demo-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $p | Out-Null
foreach ($folder in 'stock-check','stock-check-upgrade') {
    foreach ($f in 'requirements.json','actions.py','agent.json','checks.py') {
        Copy-Item -LiteralPath "./examples/$folder/$f" -Destination $p
    }
    python -I -B -X utf8 ./auto-maker/scripts/engineer.py build $p
    if ($LASTEXITCODE) { throw '构建未通过，请看上方日志' }
}
Get-Content (Join-Path $p 'versions/1.1.0/source.diff')
```

工程脚本接受已翻译好的需求、代码和验收文件。自然语言到代码的步骤由调用 Skill 的 Codex 承担。直接运行脚本不会请求模型。轻量助手仍可独立构建。

## 轻量交付

> 给仓库做个到货差异助手。只按粘贴的品名、应收数、实收数算多收或少收，缺数要问，负数拒绝，不改库存。准确计算用本地脚本，拿纸箱 20 18 试一次，给同事 ZIP。

1. 建立 [业务 SPEC](examples/receipt-difference/SPEC.md)。明确只读、无库存连接、只处理同一单位。单行和小数支持是工程假设。计算按实收减应收，缺项不补零。
2. 生成 [可维护定义](examples/receipt-difference/agent.json) 和 [计算脚本](examples/receipt-difference/scripts/compare-receipt.ps1)。同事不需要项目源码。脚本验证输入，按小数位对齐后使用大整数计算。
3. 以下命令在源码根目录复跑。dist 应为新输出位置。已有同版产物时另选目录或升版，保留原包。

```powershell
pwsh -NoProfile -File ./auto-maker/scripts/Build-Skill.ps1 -Spec ./examples/receipt-difference/agent.json -OutDir ./dist
$zip = './dist/receipt-difference-1.0.0/receipt-difference-1.0.0.zip'
Get-FileHash -LiteralPath $zip -Algorithm SHA256
Expand-Archive -LiteralPath $zip -DestinationPath './收货 助手'
$skills = Join-Path $PWD '试装/skills'
pwsh -NoProfile -File './收货 助手/install.ps1' -InstallDir $skills
pwsh -NoProfile -File './收货 助手/install.ps1' -InstallDir $skills -Verify
pwsh -NoProfile -File (Join-Path $skills 'receipt-difference/scripts/compare-receipt.ps1') -Row '纸箱 20 18'
```

4. 实测输出为 **纸箱｜应收 20｜实收 18｜少收 2**。试装目录仅用于复核文件和脚本。真正使用时在业务 ZIP 的解压目录运行默认安装命令，再在 Codex 输入 `$receipt-difference 纸箱 20 18`。检查收货数值和方向，不能据此声称库存已更新。
5. 另一个案例在 [客服交接定义](tests/fixtures/handoff.json)。把上面构建命令的 Spec 换成该路径即可生成无需额外业务脚本的交接助手。两个包都自带独立安装器与 README。

## 维护全量基线

独立快照与构建器内的 `auto-maker/assets/hermes-agent-1.0.3.zip` 完全相同。若团队的代码托管服务有单文件限制，可把快照作为独立发布附件管理，构建前放回此路径。切勿以下载链接、空文件或大文件存储指针替代安装包内的真实数据。`python -B scripts/check_git_tree.py auto-maker/assets/hermes-agent-1.0.3.zip` 使用 Git 再核实一次根树。该程序只用于维护者复核，常规安装无须 Git。

## 文件职责

```text
auto-maker-project/
├── auto-maker/                      Codex 构建器，只部署此目录
│   ├── SKILL.md                     触发范围、访谈、执行与验收
│   ├── agents/openai.yaml           界面与示例提示
│   ├── references/
│   │   ├── build.md                 定义协议、资源和打包流程
│   │   ├── full-project.md / host-map.tsv  全量工程协议及 50 项模块入口
│   │   ├── engineering.md / questions.json  兼容流程及原始问题
│   │   └── decisions.md             复杂业务的决策与验收
│   ├── scripts/Build-Skill.ps1      校验、生成、打包与 SHA-256
│   ├── scripts/project.py / snapshot.py  整仓展开、范围核验、验收记录、打包
│   ├── scripts/engineer.py / prove.py  旧版维护、通用字段与 CSV 解析
│   ├── assets/hermes-agent-1.0.3.zip  全量上游源码，含原始 LICENSE
│   ├── assets/engine/               4.0 兼容内核和许可
│   └── assets/install.ps1           共享安装器唯一维护源
├── install.ps1 / manifest.json      自动同步的发布入口和清单
├── 新主机快速安装指南.md              随主发布包提供
├── README.md / README.en.md / LICENSE
├── docs/                            需求、审查和实测记录
├── examples/host-policy/            整仓真实改动与验收演示
├── examples/stock-check/             首版工程样例
├── examples/stock-check-upgrade/     功能变更与测试
├── examples/receipt-difference/      收货示例定义、SPEC 与业务脚本
├── examples/aftersales/              旧版 DSH 售后示例和锁文件
├── skills/dsh-agent-builder/         可选兼容 Skill、界面、11 份按需资料
├── src/auto_maker/                   可选 Python CLI 与 data 内嵌归档
├── pyproject.toml                    CLI 构建元数据
├── scripts/                          release.py、check_git_tree.py 及兼容归档构建工具
├── tests/
│   ├── cases/trigger.md              提示词与预期动作
│   ├── fixtures/handoff.json         脱敏业务定义
│   ├── check_release.py              主包隔离测试
│   ├── check_source.py              全仓初始化、源码变更与复建核对
│   ├── check_engine.py               工程与收件方运行测试
│   ├── check_receipt.py              安装后计算脚本测试
│   └── test_*.py                      兼容回归
└── .github/workflows/ci.yml          Windows 与 Linux 测试配置
```

## 依赖和复测

| 范围 | 所需条件 |
|---|---|
| 主包与业务包安装 | PowerShell 7、可写的本机用户目录。使用 .NET 内置能力。当前实测小版本见验收报告 |
| 自然语言与构建 | 支持本地技能的 Codex、登录和模型网络。执行脚本需要可用的 pwsh 和宿主权限。无预设业务 API、服务、密钥或模型供应商变量 |
| 全仓开发 | 源码管理 Python 3.10+，上游解释器及示例 3.14。PM 独立环境、网络、平台授权和前端工具按实际涉及的模块配置 |
| 兼容模式与本地业务包 | Python 3.10+、标准库 sqlite3。测试版本 3.12。外部服务按实际业务单独部署 |
| 重新构建主 ZIP | Python 3.9+ 标准库。运行 scripts/release.py 生成根安装器、清单和 ZIP。安装器只编辑 auto-maker/assets/install.ps1 |
| 维护测试 | Python 3.9+、PyYAML、PowerShell 7。旧 DSH 工具用例另需 Node.js，CI 选 22。官方校验器需本地 skill-creator 的 quick_validate.py |
| 可选旧 CLI | pyproject 声明 Python 3.8+、PyYAML 5.4+、setuptools 61+。推荐 3.12。pytest 可选，无该包时只发现无参 test_ 函数。实际 DSH 或 Python 插件宿主、模型、授权或记忆服务另配 |

以下维护命令使用独立 Python 环境，Windows 示例假设已安装 Python 3.12 和 PowerShell 7。无需激活环境。下载 Python 包才需要包源网络。

```powershell
py -3.12 -m venv .venv
$python = './.venv/Scripts/python.exe'
& $python -m pip install .
& $python scripts/release.py dist
& $python tests/check_release.py ./dist/auto-maker-4.2.0.zip --log ./dist/checks.json
& $python tests/check_engine.py ./dist/auto-maker-4.2.0.zip --log ./dist/engineering.json
& $python -m unittest discover -s tests -v
& $python tests/check_receipt.py $skills ./dist/receipt-results.json
```

在另备的 3.14 环境运行 `py -3.14 tests/check_source.py ./dist/auto-maker-4.2.0.zip --log ./dist/full.json`。末行使用上面试装时设置的 $skills。可给 check_release.py 增加 `--validator` 和本机官方校验脚本的完整路径。测试会在临时目录检查用户目录隔离，无法确保隔离时停止。真实会话另按 [触发用例](tests/cases/trigger.md) 操作。构建输出和测试日志留在 dist。

## 兼容 3.3 项目

Python 命令 `auto-maker` 管理旧入口 `dsh-agent-builder`，与 Codex 提示中的 `$auto-maker` 分开。若只用 Codex 主包，可跳过此节。旧 CLI 安装默认只选 Codex，明确传 `--target auto` 才操作所有检测到的宿主。支持 dsh、workbuddy、codex、claude、all 和自定义 `--path`。DSH_HOME 与 WORKBUDDY_HOME 可选。旧版位于 .codex/skills 的副本保持原样，出现重复入口时核对路径并在配置中禁用不需要的副本。

```powershell
$cli = './.venv/Scripts/auto-maker.exe'
& $cli doctor --target dsh
& $cli install --target codex --dry-run
& $cli demo --dir ./dist/demo
& $cli new aftersales --target agent --spec ./examples/aftersales/SPEC.md --module tools --module guard --dir ./dist
& $cli run --target agent ./dist/aftersales_agent
```

旧 CLI 的 new 默认生成 DSH，Python 目标需显式指定 agent。脚手架只提供演示逻辑。检查业务实现、替换模拟数据，再按实际运行时安装。verify、probe、run 和 demo 会执行代码，只运行已审阅的可信文件。DSH 真机部署还需核实应用版本和外部服务，按 cordis.patch.yml 指定位置提供 guard-config.json 对应词表。示例的 MCP 记忆依赖 npx 与匹配版本的软件包，演示验收不启动该服务。旧 CLI 的 --force 和卸载会把原目录移入 skills 同级 .auto-maker-legacy-history，先核对其中的副本再手动恢复。修改兼容资料或示例时运行 scripts/sync_skill.py 和 scripts/sync_demo.py 后重新构建 Python 包。
