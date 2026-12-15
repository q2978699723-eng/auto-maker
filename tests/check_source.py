"""Check both an unchanged plan and a real edit using an extracted v5 package."""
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

def exercise(tmp):
    with zipfile.ZipFile(sys.argv[1]) as z:
        z.extractall(tmp/"builder")
    skill=tmp/"builder/auto-maker"
    driver=skill/"scripts/project.py"
    project=tmp/"业务 工程"
    env=dict(os.environ,HOME=str(tmp),USERPROFILE=str(tmp),PYTHONUTF8="1",PYTHONDONTWRITEBYTECODE="1")
    def call(*args,fail=False,extra=None):
        r=subprocess.run(list(map(str,args)),cwd=tmp,env=extra or env,encoding="utf-8",
                         capture_output=True,timeout=240)
        assert bool(r.returncode)==fail,(args,r.returncode,r.stdout[-600:],r.stderr[-1000:])
        return r.stdout

    def tool(action,*args,**kw):
        return call(sys.executable,"-I","-B","-X","utf8",driver,action,project,*args,**kw)
    def plan():
        return re.search(r"SHA-256 ([a-f0-9]{64})",tool("plan")).group(1)
    spec=tmp/"需求.md"
    spec.write_text("Keep the default UI",encoding="utf8")
    tool("init","--spec",spec)
    source=project/"source"
    assert not source.exists()
    cfg=project/"product.json"
    doc=json.loads(cfg.read_text(encoding="utf8"))
    task=dict(kind="reuse",change="Keep upstream behavior",files=["src/openharness/cli.py"],depends=[],checks=["native"])
    doc["tasks"]={"defaults":task}
    for item in doc["items"].values():
        item.update(answer="Use OpenHarness defaults",accept="Keep native CLI",task=["defaults"])
    def save():
        cfg.write_text(json.dumps(doc),encoding="utf8")
    save()
    tool("approve","--digest","wrong",fail=True)
    tool("export","--version","1.0.0",fail=True)
    assert not source.exists()
    tool("approve","--digest",plan())
    assert "[]" in tool("status")
    tool("export","--version","1.0.0",fail=True)
    target="src/openharness/tools/file_write_tool.py"
    path=source/target
    data=path.read_bytes()
    path.write_bytes(data+b'\nDESCRIPTION_TEST="write-read-check"\n')
    tool("status",fail=True)
    path.write_bytes(data)
    doc["tasks"]["write"]=dict(kind="change",change="Verify the wheel includes the approved source",
        files=[target],depends=["defaults"],checks=["native"])
    doc["items"]["P18"]["task"]=["write"]
    save()
    tool("status",fail=True)
    tool("approve","--digest",plan())
    path.write_bytes(data+b'\nDESCRIPTION_TEST="write-read-check"\n')
    tool("test","--check","native","--",sys.executable,"-c","raise SystemExit(1)",fail=True)
    def native():
        tool("test","--check","native","--",sys.executable,"-I","-B","-c",
             "import sys,pytest;sys.path[:0]=['src','.'];sys.exit(pytest.main(['-q','tests/test_engine/test_query_engine.py::test_query_engine_executes_tool_calls','tests/test_permissions/test_checker.py']))")
    native()
    path.write_bytes(path.read_bytes()+b"\n")
    tool("export","--version","1.0.0",fail=True)
    native()
    tool("export","--version","1.0.0")
    release=project/"releases/1.0.0"
    with zipfile.ZipFile(release/"source-1.0.0.zip") as final, zipfile.ZipFile(skill/"assets/openharness-0.1.9.zip") as orig:
        assert len(final.namelist())==452 and set(final.namelist())==set(orig.namelist())
        assert [n for n in final.namelist() if final.read(n)!=orig.read(n)]==[target]
    with zipfile.ZipFile(release/"deploy-1.0.0.zip") as z:
        z.extractall(tmp/"delivery")
    wheel=next((tmp/"delivery").glob("*.whl"))
    assert hashlib.sha256(wheel.read_bytes()).hexdigest() in (tmp/"delivery/SHA256SUMS").read_text()
    v=tmp/"venv"
    call(sys.executable,"-m","venv","--system-site-packages",v)
    binary=v/("Scripts" if os.name=="nt" else "bin")
    python=binary/("python.exe" if os.name=="nt" else "python")
    call(python,"-m","pip","install","--no-index","--no-deps","--ignore-installed",wheel)
    # A venv nested under a build venv does not inherit the build venv's dependencies.
    import sysconfig
    deps=sysconfig.get_paths()["purelib"]
    lib=Path(call(python,"-c","import sysconfig;print(sysconfig.get_paths()['purelib'])").strip())
    (lib/"test-deps.pth").write_text(deps+"\n",encoding="utf8")
    launch=dict(env,PATH=str(binary)+os.pathsep+env["PATH"])
    for cli in ["oh","openh"]:
        call(binary/(cli+".exe" if os.name=="nt" else cli),"--help",extra=launch)
    print(call(python,"-B",Path(__file__).with_name("check_loop.py").resolve(),extra=launch))
    print("PASS review, stale evidence, scope, 452 blobs, deploy ZIP, native CLI")


if __name__=="__main__":
    with tempfile.TemporaryDirectory(prefix="am5-") as folder:
        exercise(Path(folder).resolve())
