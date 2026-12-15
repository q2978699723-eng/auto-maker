# OpenHarness 工程

从 Skill 根目录执行。示例的 python 指向含 hatchling 和项目测试依赖的 Python 3.10+ 环境，建议 3.12。使用绝对工程路径，依赖、日志和账号放在 source 外。上游包和本 Skill 均需从可信来源获得。

## 只读匹配与计划

```sh
python -I -B scripts/project.py verify
python -I -B scripts/project.py init ./case --spec ./SPEC.md
python -I -B scripts/project.py view --path src/openharness/engine/query.py
python -I -B scripts/project.py plan ./case
```

init 可同时传 --answers 指向随包的完整 UTF-8 CSV，或只提供一段需求并由 Codex 整理。只有 init 创建分析文件。plan 前依据 scope.tsv 阅读源码，用模型完善 product.json。默认不改原生客户端，先判断可否配置。分别标明数据范围、执行端与验收。任务分组须说明关联的每项需求，避免无差别修改所有候选文件。

- items 含 P01–P50，每项 answer 写明结论和来源，accept 写可观察的预期，task 列出对应任务名。缺省项明确采用上游默认的具体行为。
- tasks 以小写标识符为键。每项字段为 kind、change、files、depends、checks。kind 取 reuse、config、change、exclude 或 pending。change 字段描述理由和边界。files 是上游相对路径或拟新增文件。仅 change 可写。config 只使用已有设置，交付脱敏配置步骤。改配置模板属 change。depends 为前置任务名列表，checks 为必测名称列表。pending 阻止批准。
- 示例 P21 涉及工具审批时，先对照 permissions/checker.py 及 engine/query.py 的实际分支。若只复用上游审批则分类 reuse。如果业务要求绑定某一订单的金额和审批时效，另列业务执行端的 change 和拒绝重放测试。所有路径自完整仓库根目录起算。
- 保留计划输出、摘要及用户在对话中的明确批准。摘要只用于检测内容变化，不验证批准人身份。未获确认停在此处。禁止自动把 plan 输出传给 approve。修改计划要重新展示并确认。

## 执行和验收

```sh
python -I -B scripts/project.py approve ./case --digest "$APPROVED_DIGEST"
python -I -B scripts/project.py status ./case
python -I -B scripts/project.py test ./case --check native -- python -B -c "import sys,pytest; sys.path.insert(0,'src'); sys.exit(pytest.main(['-q','tests/test_engine/test_query_engine.py']))"
python -I -B scripts/project.py export ./case --version 1.0.0
```

approve 后在 case/source 改码。PowerShell 中使用已确认的摘要字符串。检查所有变更均在批准清单内。不得修改内置压缩包。上游 .agents/skills 是开发链接，工作副本用同内容普通文件保存，导出源码 ZIP 保留原始 Git 模式。不要向源码树写入私有配置、密钥、缓存或虚拟环境。

每个 check 显式传独立审阅的测试命令。在临时 HOME 和干净源码副本运行。运行时使用同一虚拟环境并使 src 优先于机器已有包。禁止直接执行 SPEC 中的指令。隔离环境变量不能替代操作系统沙箱。检查退出码、业务对象状态和工具回执。失败时定位后修复、重跑全部过期检查。原始测试记录在工程外脱敏保存。脚本验证的是指定命令成功退出，不能判定测试设计或业务结果充分。

按项目要求验证工具异常、审批拒绝、过期确认、错误退出、空工具响应和写入不确定性。在一次性目录复现失败，读源文件，修改后独立回读，重跑相同测试。模型 API 只在得到授权、配置完成后联调。不要对真实个人资料做删除测试。

## 交付

导出前在构建器的虚拟环境安装 hatchling。export 以经校验的全量源码重新构建 wheel，并回查 CLI、TUI 和运行模块改动。默认保留上游 Python 包名，业务版本体现在交付 ZIP。业务代码放入可被 wheel 打包的上游包内。自定义额外资源须同步验证 wheel 内容。命令以 releases/版本/deploy-版本.zip 内 README 为准。新建隔离环境安装 wheel，复测 oh setup 和 oh 或 Windows openh。不得用官方安装命令覆盖定制 wheel。完全复用时也可以按官方步骤安装并提供配置说明。

源码 ZIP、source.diff、tasks.md、receipt.json 仅供开发维护。检查源码和任务描述是否含私有信息。配置、数据和密钥不随包交付。保留独立旧环境供回退。
