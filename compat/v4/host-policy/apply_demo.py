"""Replay a bounded, explicitly fictitious product change in a new project only."""
import csv
import json
from pathlib import Path
import sys

project = Path(sys.argv[1]).resolve()
source = project / "source"
product = project / "product.json"
doc = json.loads(product.read_text(encoding="utf-8"))
if doc["tasks"] or any(item["answer"] or item["accept"] for item in doc["items"].values()):
    sys.exit("仅用于刚初始化的空白演示项目，拒绝覆盖已有定义")
updates = {
    "agent/iteration_budget.py": (
        "self.max_total = max_total", "self.max_total = min(max_total, 12)"),
    "agent/memory_caller_scope.py": (
        'return f"Memory tool \'{tool_name}\' refused. Ask the operator to check `hermes logs errors`."',
        'return "记忆访问未获授权，请联系管理员。"'),
    "agent/retry_utils.py": (
        "return delay + random.Random(seed).uniform(0, jitter_ratio * delay)",
        "return min(max_delay, delay + random.Random(seed).uniform(0, jitter_ratio * delay))")
}
pending = {}
for name, (old, new) in updates.items():
    path = source/name
    if path.resolve() != path:
        sys.exit(f"拒绝链接 {path}")
    data = path.read_bytes()
    if data.count(old.encode()) != 1:
        sys.exit(f"无法识别的源码版本 {name}")
    pending[path] = data.replace(old.encode(), new.encode())
case = source/"check_policy.py"
if case.exists() or case.is_symlink():
    sys.exit("保留既有验收程序")
definitions = {
    "P34": ("privacy", "记忆提供方拒绝提示只显示统一中文，不含工具和诊断信息", "三类输入均返回同一条中文提示"),
    "P36": ("budget", "每个普通迭代计数器最多12次，更低限制优先，额外收尾机制保持原状", "并发60次仅12次成功，较小预算和退还仍有效"),
    "P47": ("retry", "通用抖动退避严格受最大秒数限制，重试次数和服务端等待指令维持原值", "上限7秒时40次均不超限，单独的Retry-After仍为30秒")
}
files = {"budget": "agent/iteration_budget.py", "privacy":"agent/memory_caller_scope.py",
         "retry":"agent/retry_utils.py"}
unchanged = set()
with (project/"scope.tsv").open(encoding="utf-8-sig", newline="") as f:
    for row in list(csv.reader(f, delimiter="\t"))[1:]:
        pid = row[0]
        if pid in definitions:
            task, answer, accept = definitions[pid]
            doc["tasks"][task] = dict(kind="change", change=answer, depends=[],
                                      files=[files[task]], checks=["policy"])
        else:
            task = "baseline"
            answer = row[1].split("。")[0] + "沿用原版本，本增量不新增相关能力"
            accept = "检查改动清单未扩展到未授权范围，原有行为不作全量认证"
            unchanged.update(row[2].split())
        doc["items"][pid].update(answer=answer, accept=accept, task=[task])
doc["tasks"]["baseline"] = dict(kind="exclude", change="增量范围限三处逻辑及外部验收入口，核实其余文件一致",
                               depends=[], files=sorted(unchanged - set(updates)), checks=["scope"])
doc["items"]["P37"].update(answer="交付可单独执行的行为验收程序", accept="核实并发预算、提示隐私及退避上限", task=["acceptance"])
doc["tasks"]["acceptance"] = dict(kind="change", change="增加独立行为验收，保留原版测试",
                                   depends=["budget", "privacy", "retry"], files=[case.name], checks=["policy"])
for path, data in pending.items():
    path.write_bytes(data)
case.write_bytes(Path(__file__).with_name("check_policy.py").read_bytes())
product.write_text(json.dumps(doc, ensure_ascii=False, indent=2)+"\n",encoding="utf-8")
