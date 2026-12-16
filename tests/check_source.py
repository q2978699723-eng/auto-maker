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
        cases=json.loads(tool("design"))
        for name,row in cases.items():
            row.update(setup="empty sandbox", input="invoke "+name, expected="read back random bytes",
                       fault="file parent is a file",fallback="refuse and preserve parent",evidence="compare disk bytes")
        cases["read"].update(input="read sample.txt",fault="read absent path",
                             expected="return the exact nonce",fallback="error without creating file")
        (project/"testplan.json").write_text(json.dumps(cases),encoding="utf8")
        return re.search(r"SHA-256 ([a-f0-9]{64})",tool("plan")).group(1)
    spec=tmp/"需求.md"
    spec.write_text("Keep the default UI",encoding="utf8")
    tool("init","--spec",spec)
    source=project/"source"
    assert not source.exists()
    cfg=project/"product.json"
    doc=json.loads(cfg.read_text(encoding="utf8"))
    task=dict(kind="reuse",change="Keep upstream behavior",files=["src/openharness/tools/file_read_tool.py"],depends=[],checks=["read"])
    doc["tasks"]={"defaults":task}
    for item in doc["items"].values():
        item.update(answer="Use OpenHarness defaults",accept="Keep native CLI",task=["defaults"])
    def save():
        cfg.write_text(json.dumps(doc),encoding="utf8")
    save()
    tool("plan",fail=True)
    (project/"testplan.json").write_text(tool("design"),encoding="utf8")
    tool("plan",fail=True)
    digest=plan()
    cases=project/"testplan.json"
    cases.write_text(cases.read_text().replace("empty sandbox","new sandbox"))
    tool("approve","--digest",digest,fail=True)
    tool("export","--version","1.0.0",fail=True)
    assert not source.exists()
    tool("approve","--digest",plan())
    standard = set(json.loads(tool("status"))["changed"])
    assert len(standard)==7
    tool("export","--version","1.0.0",fail=True)
    target="src/openharness/tools/file_write_tool.py"
    path=source/target
    data=path.read_bytes()
    path.write_bytes(data.replace(b'Wrote {path}', b'VerifiedWrite {path}'))
    tool("status",fail=True)
    path.write_bytes(data)
    doc["tasks"]["write"]=dict(kind="change",change="Verify the wheel includes the approved source",
        files=[target],depends=["defaults"],checks=["native"])
    doc["items"]["P18"]["task"]=["write"]
    extra = "src/openharness/tools/added.py"
    doc["tasks"]["second"]=dict(kind="change",change="Add a new capability",
        files=[extra],depends=["defaults"],checks=["second"])
    doc["items"]["P19"]["task"]=["second"]
    save()
    tool("status",fail=True)
    tool("approve","--digest",plan())
    assert json.loads(tool("status"))["tasks"]["write"]["needs_code"]
    path.write_bytes(data.replace(b'Wrote {path}', b'VerifiedWrite {path}'))
    tool("test","--check","native","--",sys.executable,"-c","raise SystemExit(1)",fail=True)
    def native():
        tool("test","--check","read","--",sys.executable,"-B","-c",
             "from openharness.tools.file_read_tool import FileReadTool;assert FileReadTool.name=='read_file'")
        tool("test","--check","native","--",sys.executable,"-I","-B","-c",
             "import sys,pytest;sys.path[:0]=['src','.'];sys.exit(pytest.main(['-q','tests/test_ui/test_react_backend.py::test_backend_host_surfaces_query_errors','tests/test_engine/test_query_engine.py::test_query_engine_executes_tool_calls','tests/test_permissions/test_checker.py']))")
    native()
    status = json.loads(tool("status"))
    assert status["tasks"]["second"]["needs_code"] and not status["tasks"]["write"]["missing"]
    tool("export","--version","0.1.0",fail=True)
    tool("preview","--version","0.1.0")
    candidate=project/"candidates/0.1.0/candidate-0.1.0.zip"
    with zipfile.ZipFile(candidate) as z:
        assert "仅供试用" in z.read("README.md").decode()
    assert not json.loads(tool("review","--package",candidate))["recorded_release"]
    print("PASS incremental test with unimplemented task, candidate stays separate")
    del doc["tasks"]["second"]
    doc["items"]["P19"]["task"]=["defaults"]
    save()
    tool("approve","--digest",plan())
    native()
    path.write_bytes(path.read_bytes()+b"\n")
    tool("export","--version","1.0.0",fail=True)
    native()
    tool("export","--version","1.0.0",fail=True)
    tool("preview","--version","1.0.0")
    folder=project/"cases"
    folder.mkdir()
    shutil.copyfile(Path(__file__).parent/"fixtures/accept_read.py",folder/"read.py")
    tool("accept","--version","1.0.0","--check","read")
    case=folder/"native.py"
    case.write_text("def check(): return (True, True)")
    tool("accept","--version","1.0.0","--check","native",fail=True)
    shutil.copyfile(Path(__file__).parent/"fixtures/accept_write.py",case)
    original_case = case.read_bytes()
    case.write_bytes(original_case + b"\ndef fallback(): return (True,True)\n")
    tool("accept","--version","1.0.0","--check","native",fail=True)
    case.write_bytes(original_case)
    tool("accept","--version","1.0.0","--check","native")
    case.write_bytes(case.read_bytes()+b"\n")
    tool("export","--version","1.0.0",fail=True)
    shutil.copyfile(Path(__file__).parent/"fixtures/accept_write.py",case)
    tool("export","--version","1.0.0")
    print("PASS installed wheel, no-op rejected, stale case blocked")
    release=project/"releases/1.0.0"
    assert json.loads(tool("review","--package",release/"deploy-1.0.0.zip"))["recorded_release"]
    proof = [json.loads(line) for line in (release/"runtime.jsonl").read_text().splitlines()]
    assert any(case.get("case")=="reject" and case["errors"]==[True] for case in proof)
    with zipfile.ZipFile(release/"source-1.0.0.zip") as final, zipfile.ZipFile(skill/"assets/openharness-0.1.9.zip") as orig:
        assert len(final.namelist())==453 and set(final.namelist())==set(orig.namelist())|standard
        assert {n for n in orig.namelist() if final.read(n)!=orig.read(n)}==standard.intersection(orig.namelist())
        assert b"VerifiedWrite" in final.read(target)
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
    print(call(python,"-I","-B",skill/"scripts/check_harness.py",extra=launch))
    print(call(python,"-B",Path(__file__).with_name("check_loop.py").resolve(),extra=launch))
    orphan = "src/openharness/permissions/checker.py"
    doc["tasks"]["guard"] = dict(kind="change", change="Exercise policy gate",
        files=[orphan], depends=["defaults"], checks=["guard"])
    doc["items"]["P19"]["task"] = ["guard"]
    save()
    tool("approve","--digest",plan())
    with (source/orphan).open("ab") as handle:
        handle.write(b"\ndef evaluate_unused_scope(): return False\n")
    native()
    tool("test","--check","guard","--",sys.executable,"-c","pass")
    tool("preview","--version","1.0.1",fail=True)
    tool("export","--version","1.0.1",fail=True)
    assert not (project/"releases/1.0.1").exists()
    print("PASS orphan policy blocked before deployment")
    print("PASS review, stale evidence, scope, 452 blobs, deploy ZIP, native CLI")


if __name__=="__main__":
    with tempfile.TemporaryDirectory(prefix="am5-") as folder:
        exercise(Path(folder).resolve())
