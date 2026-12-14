"""Exercise the shipped Skill and an actual, limited, full-tree change. Requires Python 3.14."""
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

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT/"examples/host-policy"
py = sys.executable
parser = argparse.ArgumentParser()
parser.add_argument("package", type=Path)
parser.add_argument("--pwsh", default=shutil.which("pwsh"))
parser.add_argument("--log", type=Path)
parser.add_argument("--outputs", type=Path)
parser.add_argument("--previous", type=Path)
args = parser.parse_args()
results = []


def check(title, expected, actual):
    ok = expected == actual
    results.append([title, "独立目录", str(expected), str(actual), "通过" if ok else "未通过"])
    print(title, actual, flush=True)
    if not ok:
        raise AssertionError((title, expected, actual))


def exercise(base):
    pwsh = str(Path(args.pwsh).resolve())
    home = base/"用户"
    home.mkdir()
    env = dict(os.environ, HOME=str(home), USERPROFILE=str(home), HERMES_HOME=str(home/"profile"),
               HERMES_RUNTIME_DIR=str(home/"runtime"), PYTHONDONTWRITEBYTECODE="1",
               POWERSHELL_TELEMETRY_OPTOUT="1")
    target = base/"团队 目录"/"skills"
    skill = target/"auto-maker"
    release = base/"解压"
    project = base/"工程 a"
    source = project/"source"

    def cmd(title, *argv, rc=0, cwd=base):
        p = subprocess.run(list(map(str,argv)), cwd=cwd, env=env, capture_output=True,
                           timeout=420, encoding="utf-8", errors="replace")
        if p.returncode != rc:
            print(p.stdout[-1000:], p.stderr[-1400:])
        check(title, rc, p.returncode)
        return p.stdout+p.stderr

    def install(title, path, *flags):
        cmd(title, pwsh,"-NoProfile","-NonInteractive","-File",path/"install.ps1","-InstallDir",target,*flags)

    if args.previous:
        with zipfile.ZipFile(args.previous) as z:
            z.extractall(base/"old")
        install("安装原版",base/"old")
    with zipfile.ZipFile(args.package) as z:
        z.extractall(release)
    install("新版安装", release, *(["-Upgrade"] if args.previous else []))
    install("安装校验", release, "-Verify")
    installed = skill/"assets/hermes-agent-1.0.3.zip"
    check("仅一个发现入口", ["SKILL.md"], [p.relative_to(skill).as_posix() for p in skill.rglob("SKILL.md")])
    survey = base/"input.csv"
    with (release/"50项产品定义.csv").open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    rows[1][2] = "独立收货员"
    with survey.open("w", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerows(rows)
    release.rename(base/"源已移开")
    driver = [py,"-I","-B","-X","utf8",skill/"scripts/project.py"]
    def op(title, action, *argv, rc=0):
        return cmd(title,*driver,action,project,*argv,rc=rc)
    verified = cmd("逐文件验证上游 Git 树",*driver,"verify")
    check("提交内容与官方根树相符", True, "e457870982bb1b3092ad159e3d94a2a58d070a46" in verified)
    op("导入 CSV 并展开", "init","--answers", survey)
    data = json.loads((project/"product.json").read_text(encoding="utf-8"))
    check("导入答案", "独立收货员",data["items"]["P01"]["answer"])
    with zipfile.ZipFile(installed) as z:
        check("可编辑文件总数",31253,sum(p.is_file() for p in source.rglob("*")))
        check("文件总字节",318229032,sum(i.file_size for i in z.infolist()))
        check("保留执行位的文件数",133,sum(i.external_attr >> 16 == 0o100755 for i in z.infolist()))
        different = [n for n in z.namelist() if z.read(n) != (source/n).read_bytes()]
        check("初始副本内容差异",0,len(different))
    op("重复初始化不覆盖","init",rc=1)
    op("未决需求不能绑定任务","plan",rc=1)
    cmd("来源抽检", py, ROOT/"scripts/audit_source.py", source)
    out = cmd("原始行为不满足新增业务条件", py,"-I","-B", DEMO/"check_policy.py",cwd=source,rc=1)
    check("三条真实行为差异",True,"failures=3" in out)
    cmd("示例拒绝覆盖用户答案",py,DEMO/"apply_demo.py",project,rc=1)
    data["items"]["P01"]["answer"] = ""
    (project/"product.json").write_text(json.dumps(data), encoding="utf-8")
    cmd("按限定示例修改原仓库",py,DEMO/"apply_demo.py",project)
    plan = op("任务拆分与依赖检查","plan")
    check("覆盖 50 个编号",True,all(f"- P{i:02}　" in plan for i in range(1,51)))
    op("变更范围核实","status")
    op("缺测试不能导出","export","--version","1.0.0",rc=1)
    file = source/"agent/retry_utils.py"
    wanted = file.read_bytes()
    test = ["--check","policy","--",py,"-I","-B","check_policy.py"]
    with zipfile.ZipFile(installed) as z:
        file.write_bytes(z.read("agent/retry_utils.py"))
    op("任务未产生改动","status",rc=1)
    file.write_bytes(wanted)
    op("验收行为","test",*test)
    op("全量范围验证","test","--check","scope","--",py,"-I","-B",DEMO/"check_scope.py",installed)
    file.write_bytes(wanted+b"\n")
    op("变更后证据过期","export","--version","1.0.0",rc=1)
    file.write_bytes(wanted)
    note = source/"README.md"
    old = note.read_bytes()
    note.write_bytes(old+b"\n")
    op("阻止未声明的原文件改动","status",rc=1)
    note.write_bytes(old)
    reused = source/"gateway/owner_identity.py"
    old = reused.read_bytes()
    reused.write_bytes(old+b"\n")
    op("禁止通过复用或排除任务引入修改","status",rc=1)
    reused.write_bytes(old)
    (source/"private-local-data.txt").write_text("synthetic local note",encoding="utf-8")
    op("完整源码打包","export","--version","1.0.0")
    output = project/"releases/1.0.0"
    package = output/"source-1.0.0.zip"
    check("散列",True,hashlib.sha256(package.read_bytes()).hexdigest() ==
          json.loads((output/"receipt.json").read_text())["sha256"])
    op("防止同版本覆盖","export","--version","1.0.0",rc=1)
    with zipfile.ZipFile(installed) as a, zipfile.ZipFile(package) as b:
        check("保留所有上游文件",0,len(set(a.namelist()) - set(b.namelist())))
        check("只引入验收代码",["check_policy.py"],sorted(set(b.namelist()) - set(a.namelist())))
        check("原始文件内容变更",["agent/iteration_budget.py","agent/memory_caller_scope.py","agent/retry_utils.py"],
              sorted(n for n in a.namelist() if a.read(n)!=b.read(n)))
        b.extractall(base/"another")
    cmd("从发行源码独立跑业务断言",py,"-I","-B","check_policy.py",cwd=base/"another")
    cmd("从发行源码独立核对范围",py,"-I","-B",DEMO/"check_scope.py",installed,cwd=base/"another")
    if args.outputs:
        args.outputs.mkdir(exist_ok=True,parents=True)
        for path in output.iterdir():
            shutil.copyfile(path,args.outputs/path.name)
        shutil.copyfile(project/"product.json",args.outputs/"product.json")
        shutil.copyfile(project/"scope.tsv",args.outputs/"scope.tsv")
    if args.previous:
        install("回退",base/"源已移开","-Rollback")
        install("旧版校验",base/"old","-Verify")
        install("恢复新版",base/"源已移开","-Upgrade")
    install("卸载",base/"源已移开","-Uninstall")
    check("移除安装文件",False,skill.exists())


if __name__ == "__main__":
    if sys.version_info[:2] != (3,14):
        parser.error("run the upstream acceptance sample with Python 3.14")
    try:
        with tempfile.TemporaryDirectory(prefix="full-") as tmp:
            exercise(Path(tmp).resolve())
    finally:
        if args.log:
            args.log.write_text(json.dumps(results, ensure_ascii=False, indent=2),encoding="utf-8")
