"""Exercise the installed builder and two revisions in an isolated home. Python 3.10+."""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile


def dump(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def record(title, expected, actual):
    rows.append([title, "隔离主机目录", str(expected), str(actual),
                 "通过" if actual == expected else "未通过"])
    print(*rows[-1], sep=" | ", flush=True)
    if actual != expected:
        raise AssertionError(title)


def run(base, args):
    home = base/"新 用户"
    home.mkdir()
    env = dict(os.environ, USERPROFILE=str(home), HOME=str(home), CODEX_HOME=str(home/".codex"),
               POWERSHELL_TELEMETRY_OPTOUT="1")
    pwsh = str(Path(args.pwsh).resolve())
    release = base/"解压 副本"
    skill = base/"skills/auto-maker"
    project = base/"业务 [A] 单"
    fixture = Path(__file__).resolve().parents[1]/"examples/stock-check"
    shutil.copytree(fixture, project, ignore=shutil.ignore_patterns("versions", "__pycache__"))

    def cmd(title, command, rc=0, data=None, custom=None):
        proc = subprocess.run(list(map(str, command)), cwd=base, env=custom or env, timeout=120,
                              capture_output=True, input=data)
        if proc.returncode != rc:
            print((proc.stdout + proc.stderr).decode("utf-8", "replace")[-3000:])
        record(title, rc, proc.returncode)
        return proc.stdout

    def install(title, package, *options, rc=0, custom=None):
        cmd(title, [pwsh, "-NoProfile", "-NonInteractive", "-File", package/"install.ps1",
                    "-InstallDir", skill.parent, *options], rc, custom=custom)

    if args.previous:
        old = base/"3.4"
        with zipfile.ZipFile(args.previous) as archive:
            archive.extractall(old)
        install("安装实际 3.4 旧包", old)
    with zipfile.ZipFile(args.zip) as archive:
        archive.extractall(release)
    install("安装构建器", release, *(["-Upgrade"] if args.previous else []))
    install("构建器校验", release, "-Verify")
    # Legacy v4 port stays in the repository for compatibility testing only.
    legacy=Path(__file__).resolve().parents[1]/"compat/v4"
    shutil.copytree(legacy/"assets/engine",skill/"assets/engine")
    for tool in ("engineer.py","prove.py"):
        shutil.copyfile(legacy/"scripts"/tool,skill/"scripts"/tool)
    survey = release/"50项产品定义.csv"
    with survey.open(encoding="utf-8-sig", newline="") as f:
        table = list(csv.reader(f))
    record("问卷列与编号数", [4, 50], [len(table[0]), len({r[0] for r in table[1:]})])
    req = project/"requirements.json"
    spec = project/"agent.json"
    doc = load(req)
    for row in table[1:]:
        row[2] = doc["items"][row[0]]["answer"]
    sheet = base/"调查.csv"
    with sheet.open("w", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerows(table)
    driver = [sys.executable, "-I", "-B", "-X", "utf8", skill/"scripts/engineer.py"]
    draft = base/"draft"
    init = [*driver, "init", draft, "--answers", sheet]
    cmd("导入仅含业务答案的 CSV", init)
    imported = load(draft/"requirements.json")
    record("50 项答案逐项保留", 50, sum(v["answer"] == doc["items"][k]["answer"]
                                      for k,v in imported["items"].items()))
    cmd("保留已导入项目", init, 1)
    cmd("不完整定义不得建包", [*driver, "build", draft], 1)
    table[-1] = table[-2]
    with sheet.open("w", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerows(table)
    cmd("拒绝重复编号", [*driver, "init", base/"bad", "--answers", sheet], 1)
    release.rename(base/"发布源离线")
    plan = [*driver, "plan", project]
    build = [*driver, "build", project, "--pwsh", pwsh]
    for name, edit in [
        ("漏项", lambda x: x["items"].pop("P01")),
        ("空答案", lambda x: x["items"]["P02"].update(answer="")),
        ("越界有效期", lambda x: x["items"]["P12"].update(ttl=0)),
        ("非法工具名", lambda x: x["items"]["P18"]["tools"].update({"bad.name": {}})),
        ("缺少角色", lambda x: x["items"]["P18"]["tools"]["compare"].update(roles=[])),
        ("循环依赖", lambda x: x["tasks"]["flow"].update(depends=["failure"])),
        ("无关联开发任务", lambda x: x["items"]["P50"].update(task="absent")),
    ]:
        bad = json.loads(json.dumps(doc))
        edit(bad)
        dump(req, bad)
        cmd("拒绝" + name, plan, 1)
    dump(req, doc)
    cmd("业务任务排序", plan)
    cmd("缺失 PowerShell", build[:-1]+[base/"missing"], 1)
    cmd("首版改码、测试与发布", build)
    versions = project/"versions"
    first = versions/"1.0.0"
    archive1 = next((first/"dist").rglob("*.zip"))
    digest = hashlib.sha256(archive1.read_bytes()).digest()
    cmd("同版保护", build, 1)
    record("任务实测记录数", 9, len(load(first/"proof.json")))
    record("开发包差异包含工具注册", True, "registry.register(" in (first/"source.diff").read_text(encoding="utf-8"))
    product = base/"收件人"
    with zipfile.ZipFile(archive1) as archive:
        archive.extractall(product)
        record("业务包仅含运行资源", sorted(["manifest.json","install.ps1","README.md","stock-check/SKILL.md",
            "stock-check/agents/openai.yaml","stock-check/scripts/actions.py","stock-check/scripts/core.py",
            "stock-check/assets/NOTICE.txt"]), sorted(archive.namelist()))
    install("业务机缺少 Python", product, custom=dict(env, PATH=str(base/"empty")), rc=2)
    install("业务包独立安装", product)
    install("业务包校验", product, "-Verify")
    child = skill.parent/"stock-check"
    if args.validator:
        cmd("业务包官方校验", [args.validator_python, args.validator.resolve(), child], custom=dict(os.environ))
    tool = [sys.executable, "-I", "-B", "-X", "utf8", child/"scripts/core.py"]

    def call(title, expected, **query):
        data = json.dumps(query).encode()
        result = json.loads(cmd(title+"退出码", tool, int("error" in expected), data))
        record(title, expected, result)

    opened = json.loads(cmd("安装后启动", tool, data=b'{"op":"open"}'))
    sid = opened["session"]
    record("可见工具", ["compare", "summary"], opened["tools"])
    common = dict(op="call", session=sid, name="compare")
    call("A仓核对", {"result": {"仓位":"A","差额":-2,"结论":"少收"}}, **common,
         args=dict(warehouse="A", expected=20, actual=18))
    call("B仓拒绝", {"error":"DENIED"}, **common, args=dict(warehouse="B", expected=20, actual=18))
    call("缺实收", {"error":"INVALID_FIELDS"}, **common, args=dict(warehouse="A",expected=20))
    call("拒绝后计数不变", {"result":{"核对笔数":1,"差异笔数":1}}, op="call", session=sid, name="summary", args={})
    call("关闭", {"closed":True}, op="close", session=sid)
    call("关闭后拒绝", {"error":"INVALID_SESSION"}, op="call", session=sid, name="summary", args={})

    obj = load(spec)
    obj["version"] = "1.1.0"
    dump(spec, obj)
    doc["tasks"]["scope"]["targets"].append("actions.absent")
    dump(req, doc)
    cmd("指定函数没有实际调用", build, 1)
    doc["tasks"]["scope"]["targets"].pop()
    doc["items"]["P47"].update(answer="上限改为10次", accept="第11次停止", calls=10)
    doc["items"]["P36"].update(answer="10次工具调用", accept="第11次停止")
    dump(req, doc)
    cmd("改上限而旧断言仍为12时阻断", build, 1)
    record("失败不发布新版本", ["1.0.0"], sorted(p.name for p in versions.iterdir()))
    record("旧包字节未改变", True, hashlib.sha256(archive1.read_bytes()).digest() == digest)
    checks = project/"checks.py"
    checks.write_text(checks.read_text(encoding="utf-8").replace("range(12)", "range(10)"), encoding="utf-8")
    obj["steps"][1] = obj["steps"][1].replace("11 笔", "9 笔")
    dump(spec, obj)
    cmd("同步业务规则与验收后发布", build)
    second = versions/"1.1.0"
    record("变更 P 项", True, "P36, P47" in (second/"tasks.md").read_text(encoding="utf-8"))
    record("上限写入实际代码", True, "900, 10, 512" in (second/"core.py").read_text(encoding="utf-8"))
    package = base/"新版"
    with zipfile.ZipFile(next((second/"dist").rglob("*.zip"))) as z:
        z.extractall(package)
    install("业务包升级", package, "-Upgrade")
    install("业务包回退", package, "-Rollback")
    install("业务包回退校验", product, "-Verify")
    install("业务包卸载", product, "-Uninstall")
    if args.example:
        args.example.mkdir(exist_ok=True, parents=True)
        for f in (archive1, archive1.with_suffix(".zip.sha256"), first/"tasks.md", first/"proof.json", first/"source.diff"):
            shutil.copy2(f, args.example/f.name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("zip", type=Path)
    parser.add_argument("--pwsh", default=shutil.which("pwsh"))
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--example", type=Path)
    parser.add_argument("--validator", type=Path)
    parser.add_argument("--validator-python", default=sys.executable)
    parser.add_argument("--log", type=Path)
    args = parser.parse_args()
    rows = []
    try:
        with tempfile.TemporaryDirectory() as folder:
            run(Path(folder).resolve(), args)
    finally:
        if args.log:
            dump(args.log, rows)
