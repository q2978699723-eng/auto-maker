# 从定义到独立发布包

把本次交付写成 UTF-8 JSON 对象。字段见下表，除 resources 均必填。若已有定义，保留历史版本，输出到新目录。每项文本用单行，最多 1000 字符。以下为字段契约，无需照抄案例文案。

| 字段 | 取值 |
|---|---|
| name / version | 一个简短英文标识，最多 63 位，小写字母、数字、单连字符。优先字母开头，避开已有名称、系统保留名和 YAML 布尔字。版本为三段数字字符串，如 1.0.0 |
| title / summary | 展示名、25–64 字界面摘要 |
| description | 前置匹配业务和意图，说明适用与相似排除场景，不含尖括号 |
| audience / inputs | 谁使用，输入格式、必要字段、允许的数据来源与时效 |
| steps / limits | 两个非空字符串数组，分别给实际业务步骤和不可做的事，包含停止及转人工规则 |
| missing / output | 信息不足或依赖失败如何处理，正常输出格式及核对方法 |
| cases | 对象，包含 normal、missing、outside 三个对象。各有 request 和 expect，分别是不同的脱敏用户原话和可核对的结果。反例测试为业务边界，另检查一条无需调用的相似请求 |
| resources | 可省略。数组每项只有 path 和 usage，写明何时读或执行、参数和依赖。仅支持定义同级子目录 references 下的 md、scripts 下的 ps1、assets 下的 txt、json 或 csv，文件名以小写字母开头，只含小写字母、数字、连字符。每项最多 256K 字符，不跟随链接 |

每个字段都可能出现在收件人的包中。将样例当作待发送的公开文本检查。不要把用户原始材料、账号、本机目录或密钥写入。资源仅选经审阅的自有文件，脚本不得加载工作区外的隐含依赖。脚本解析与敏感文本筛查不能替代人工审查。

在当前项目中设 `$skillRoot` 为本 Skill 入口所在目录的绝对路径，`$project` 为输出项目的绝对路径，再执行下列命令。路径可能有空格，避免拼接命令行。

```powershell
pwsh -NoProfile -File (Join-Path $skillRoot 'scripts/Build-Skill.ps1') -Spec (Join-Path $project 'agent.json') -OutDir (Join-Path $project 'dist')
```

在 dist 下取本次输出的名称和版本目录。package 是解压布局，ZIP 是发送文件，sha256 单独核对。出现同版冲突时保留旧版，发布修订则升版本，重跑同一测试则换新的临时输出目录。用 `Expand-Archive -LiteralPath $zip -DestinationPath $fresh` 解压到新临时目录。先安装再校验，检查两次退出码均为 0。

```powershell
$entry = Join-Path $fresh 'install.ps1'
$isolated = Join-Path $fresh 'check/skills'
pwsh -NoProfile -File $entry -InstallDir $isolated
pwsh -NoProfile -File $entry -InstallDir $isolated -Verify
```

隔离路径只证明安装行为。对每条请求记录期望、实际、证据与状态。不能在新会话测试就标为未验证。使用者安装时进入解压目录执行 `pwsh -NoProfile -File ./install.ps1`，从包内 README 取得首次请求。
