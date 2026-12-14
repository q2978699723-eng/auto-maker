"""Exercise a finished release, not the source tree. Python 3.9+, PyYAML, pwsh."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

import yaml

HERE = Path(__file__).resolve().parent
PARSER = argparse.ArgumentParser()
PARSER.add_argument("zip", type=Path)
PARSER.add_argument("--pwsh", default=shutil.which("pwsh"))
PARSER.add_argument("--validator", type=Path)
PARSER.add_argument("--log", type=Path)
ARGS = PARSER.parse_args()
if not ARGS.pwsh:
    PARSER.error("需要 PowerShell 7")
PWSH = str(Path(ARGS.pwsh).resolve())
rows = []


def check(name, condition, want, got):
    rows.append([name, "隔离目录", want, str(got), "通过" if condition else "未通过"])
    print(*rows[-1], sep=" | ", flush=True)
    if not condition:
        raise AssertionError(name)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest().upper()


def write(path, obj):
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def inspect_skill(skill):
    entry = (skill / "SKILL.md").read_text(encoding="utf-8")
    front = yaml.safe_load(entry.split("---", 2)[1])
    ui = yaml.safe_load((skill / "agents/openai.yaml").read_text(encoding="utf-8"))
    fields = ui["interface"]
    check(skill.name + " 元数据", front["name"] == skill.name and front["description"]
          and "$"+skill.name in fields["default_prompt"] and 25 <= len(fields["short_description"]) <= 64
          and ui.get("policy", {}).get("allow_implicit_invocation", True),
          "目录名、描述、提示词、自动发现策略一致", front["name"])
    bad = []
    for doc in skill.rglob("*.md"):
        text = doc.read_text(encoding="utf-8")
        if re.search(r"\b(TODO|FIXME|TBD)\b|待填写|待补充",text):
            bad.append(doc.name)
        for link in re.findall(r"\]\(([^)]+)\)", text):
            if not link.startswith(("https://", "#")) and not (doc.parent/link).is_file():
                bad.append(link)
    check(skill.name + " 文档", not bad,"无失效链接或未完成占位", "问题数 " + str(len(bad)))
    if ARGS.validator:
        result = subprocess.run([sys.executable, str(ARGS.validator), str(skill)], capture_output=True,
                                text=True, encoding="utf-8", timeout=20)
        check(skill.name + " quick_validate",result.returncode == 0,"官方脚本退出 0",result.stdout.strip())


def main(base):
    home = base/"新 用户"
    home.mkdir()
    project = base/"另一 工作目录"
    project.mkdir()
    env = dict(os.environ, HOME=str(home), USERPROFILE=str(home), CODEX_HOME=str(home/".codex"),
               POWERSHELL_TELEMETRY_OPTOUT="1")
    release = base/"独立 解压 包"
    with zipfile.ZipFile(ARGS.zip) as z:
        z.extractall(release)
        check("ZIP 自检", not z.testzip() and not any(
            x.startswith(("tests/", "src/", ".git/", "examples/")) or "__pycache__" in x for x in z.namelist()
        ), "CRC 正确，无工程测试和缓存", f"{len(z.namelist())} 文件")
    entry = release/"install.ps1"
    runtime = home/".agents/skills/auto-maker"

    def invoke(title, script, *args, rc=0, child_env=None, contains=None):
        r = subprocess.run([PWSH, "-NoProfile", "-NonInteractive", "-File", str(script), *map(str,args)],
                           cwd=project, env=child_env or env, capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=40)
        output = r.stdout+r.stderr
        ok = r.returncode == rc and (not contains or contains in output)
        if not ok:
            print(output, flush=True)
        check(title,ok, f"退出 {rc}" + (f" 并提示 {contains}" if contains else ""),
              f"退出 {r.returncode}" + (f" 已提示 {contains}" if contains and contains in output else ""))
        return output

    # Verify that this process sees the isolated HOME before running the default installer.
    probe = subprocess.check_output([PWSH,"-NoProfile","-Command","[Console]::Write($HOME)"],
                                    cwd=project,env=env).decode("utf-8")
    if Path(probe).resolve() != home.resolve():
        raise RuntimeError("宿主未隔离 HOME，停止，防止修改真实用户目录")
    invoke("全新用户安装",entry)
    invoke("校验已装文件",entry,"-Verify")
    manifest = json.loads((release/"manifest.json").read_text(encoding="utf-8"))
    files = {f.relative_to(runtime).as_posix():digest(f) for f in runtime.rglob("*") if f.is_file()}
    check("安装范围和哈希",files == manifest["files"],"只部署清单文件",f"{len(files)} 个文件逐项一致")
    inspect_skill(runtime)
    invoke("重复安装",entry,contains="相同版本")
    other = base/"自定义 [部门] 路径"/"skills"
    invoke("中文、空格、自定义目录及不同工作目录",entry,"-InstallDir",other)
    invoke("自定义校验",entry,"-InstallDir",other,"-Verify")
    invoke("无 CLI 时离线安装",entry,"-InstallDir",base/"offline"/"skills",
           child_env=dict(env,PATH=str(base/"empty")),contains="未在 PATH")
    conflict = base/"foreign"/"skills"/"auto-maker"
    conflict.mkdir(parents=True)
    marker = conflict/"owner.txt"
    marker.write_text("untouched")
    invoke("保留异主目录",entry,"-InstallDir",conflict.parent,"-Upgrade",rc=4)
    check("冲突目录内容保全",marker.read_text()=="untouched","无变化",marker.read_text())
    duplicate = conflict.rename(conflict.with_name("different-folder"))
    (duplicate/"SKILL.md").write_text('---\nname: "auto-maker"\ndescription: test\n---\n')
    invoke("异目录同名",entry,"-InstallDir",duplicate.parent,rc=4)
    old = runtime/"SKILL.md"
    original = old.read_bytes()
    old.write_bytes(original.replace(b'4.2.0',b'4.0.0'))
    note = runtime/"local-note.txt"
    note.write_text("preserve")
    invoke("未显式升级",entry,rc=4)
    invoke("显式升级旧版",entry,"-Upgrade")
    invoke("升级后校验",entry,"-Verify")
    invoke("版本回退",entry,"-Rollback")
    check("恢复本地改动",note.read_text()=="preserve" and b"4.0.0" in old.read_bytes(),
          "旧版本与本地文件同时恢复","4.0.0 + preserve")
    # Inject a final read failure without changing the release script or package files.
    wrapper = project/"inject.ps1"
    wrapper.write_text(r"""
param($Installer,$Live)
function Get-FileHash {
    param($LiteralPath,$Algorithm)
    if (($LiteralPath -eq $Live) -and ([IO.File]::ReadAllText($Live).Contains('4.2.0'))) {
        throw 'simulated final read failure'
    }
    Microsoft.PowerShell.Utility\Get-FileHash -LiteralPath $LiteralPath -Algorithm $Algorithm
}
& $Installer -Upgrade
exit $LASTEXITCODE
""",encoding="utf-8")
    invoke("切换后注入读失败",wrapper,entry,old,rc=5,contains="已恢复安装前状态")
    check("失败恢复",note.read_text()=="preserve" and b"4.0.0" in old.read_bytes(),
          "旧版及修改还在","4.0.0 + preserve")
    invoke("恢复后升级重试",entry,"-Upgrade")
    invoke("卸载",entry,"-Uninstall")
    check("运行目录移除",not runtime.exists(),"原路径不存在",str(runtime.exists()))
    invoke("重复卸载",entry,"-Uninstall")
    invoke("卸载后重装",entry)
    payload = release/"auto-maker/SKILL.md"
    payload.write_bytes(original+b"modified")
    invoke("源文件被修改",entry,"-Upgrade",rc=3)
    payload.unlink()
    invoke("源文件缺失",entry,rc=3)
    payload.write_bytes(original)
    (release/"auto-maker/extra.txt").write_text("extra")
    invoke("多出非清单文件",entry,rc=3)
    release.rename(base/"源已移开")
    builder = runtime/"scripts/Build-Skill.ps1"
    spec = project/"agent.json"
    dist = project/"dist"
    definition = json.loads((HERE/"fixtures/handoff.json").read_text(encoding="utf-8"))
    write(spec,definition)
    build_args = ("-Spec",spec,"-OutDir",dist)
    invoke("安装后脱离发布目录生成助手",builder,*build_args)
    child = next(dist.rglob("*.zip"))
    before = digest(child)
    invoke("拒绝同版本重复输出",builder,*build_args,rc=2)
    check("原产物未覆盖",before == digest(child),"SHA-256 不变","一致")
    invoke("缺失命令参数",builder,rc=2)
    for field, value in [("name","con"),("name","../bad"),("name","a"*64),
                         ("steps",[]),("version","1"),("output","TODO"),
                         ("summary","过短"),("output","token=synthetic_example")]:
        write(spec,dict(definition, **{field:value}))
        invoke("异常输入 "+field+" "+str(value)[:10],builder,*build_args,rc=2)
    spec.write_text("{",encoding="utf-8")
    invoke("JSON 解析失败",builder,*build_args,rc=2)
    write(spec,dict(definition, name="b"*63, resources=[dict(path="references/rules.md",usage="查阅业务规则")]))
    invoke("资源缺失",builder,*build_args,rc=3)
    (project/"references").mkdir()
    (project/"references/rules.md").write_text("工单按编号分组。",encoding="utf-8")
    invoke("63 字符名称和显式知识文件",builder,*build_args)
    check("资源确实入包",(dist/("b"*63+"-1.0.0")/"package"/("b"*63)/"references/rules.md").exists(),
          "仅添加声明的资源","rules.md 已复制")
    readme = dist/("b"*63+"-1.0.0")/"package/README.md"
    refs = re.findall(r"\]\(([^)]+)\)",readme.read_text(encoding="utf-8"))
    check("业务 README 资源路径",len(refs)==2 and all((readme.parent/link).is_file() for link in refs),
          "主文档、资源均可定位",f"{len(refs)} 个链接")
    check("失败暂存清理",not list(dist.glob(".build-*")),"无残留","0")
    customer = base/"接收方"
    with zipfile.ZipFile(child) as z:
        z.extractall(customer)
        check("业务 ZIP 独立性",not z.testzip() and set(z.namelist())=={
            "install.ps1","README.md","manifest.json","ticket-handoff/SKILL.md",
            "ticket-handoff/agents/openai.yaml"},"无构建器、输入和测试目录",f"{len(z.namelist())} 文件")
    child_entry = customer/"install.ps1"
    member = base/"新同事"/"skills"
    invoke("收件人独立安装",child_entry,"-InstallDir",member)
    invoke("收件人哈希校验",child_entry,"-InstallDir",member,"-Verify")
    inspect_skill(member/"ticket-handoff")
    invoke("业务助手卸载",child_entry,"-InstallDir",member,"-Uninstall")


try:
    with tempfile.TemporaryDirectory(prefix="am-test-") as folder:
        main(Path(folder).resolve())
finally:
    if ARGS.log:
        write(ARGS.log,rows)
