"""Build via installed Auto Maker, then exercise the standalone agent against a loopback model."""
import argparse
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from threading import Thread
import zipfile

ROOT = Path(__file__).resolve().parents[1]
KEY = "local-test-only"
ITEM = "A17 小李 周五核实库存"
PREF = "优先显示待办"
REQUESTS = []


class Model(BaseHTTPRequestHandler):
    def do_POST(self):
        if self.path != "/v1/chat/completions" or self.headers.get("Authorization") != "Bearer " + KEY:
            self.send_error(401)
            return
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        REQUESTS.append(body)
        messages = body["messages"]
        last = messages[-1]
        response = {"role":"assistant","content":"已完成"}
        if last["role"] == "user":
            action = "read_file"
            args = {"name":"输入.txt"}
        elif last.get("tool_call_id") == "read_file":
            action = "create_file"
            args = {"name":"交班.md","text":json.loads(last["content"])["text"]}
        else:
            action = None
        if action:
            response["tool_calls"] = [{"id":action,"type":"function","function":{
                "name":action,"arguments":json.dumps(args,ensure_ascii=False)}}]
            response["content"] = None
        data = json.dumps({"choices":[{"message":response}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type","application/json")
        self.send_header("Content-Length",str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def exercise(tmp, archive, outputs):
    home = tmp/"新 用户"
    home.mkdir()
    env = dict(os.environ, HOME=str(home),USERPROFILE=str(home),PYTHONUTF8="1",
               NO_PROXY="localhost,127.0.0.1",no_proxy="localhost,127.0.0.1",
               AUTO_MAKER_MODEL_KEY=KEY)
    def run(*args, stdin="", rc=0):
        proc = subprocess.run(list(map(str,args)),input=stdin,cwd=tmp,env=env,timeout=300,
                              encoding="utf-8",capture_output=True)
        if proc.returncode != rc:
            raise AssertionError((args,proc.returncode,proc.stdout[-500:],proc.stderr[-500:]))
        return proc.stdout.strip()
    def ps(script,*args):
        return run("pwsh","-NoProfile","-File",script,*args)
    def py(script,*args,**kwargs):
        return run(sys.executable,"-I","-B","-X","utf8",script,*args,**kwargs)
    def unzip(archive,folder):
        with zipfile.ZipFile(archive) as z:
            z.extractall(folder)
    unzip(archive,tmp/"release")
    skills = tmp/"skills"
    ps(tmp/"release/install.ps1","-InstallDir",skills)
    builder = skills/"auto-maker"
    project = tmp/"project"
    py(builder/"scripts/project.py","init",project)
    source = project/"source"
    team = source/"team_agent"
    team.mkdir()
    shutil.copyfile(builder/"assets/chat/chat.py",team/"chat.py")
    shutil.copyfile(ROOT/"examples/team-notes/agent.json",team/"agent.json")
    ps(builder/"scripts/Build-Skill.ps1","-Spec",team/"agent.json","-AgentSource",source,"-OutDir",tmp/"dist")
    child = next((tmp/"dist").rglob("*.zip"))
    unzip(child,tmp/"own")
    ps(tmp/"own/install.ps1","-InstallDir",skills)
    ps(tmp/"own/install.ps1","-InstallDir",skills,"-Verify")
    agent = skills/"team-notes/scripts/chat.py"
    def chat(*args,**kwargs):
        return py(agent,*args,**kwargs)
    def local(op,args,rc=0):
        return json.loads(chat("--local",stdin=json.dumps(dict(name=op,args=args)),rc=rc))
    folder = Path(chat("--files"))
    assert folder.is_relative_to(home)
    (folder/"输入.txt").write_text(ITEM,encoding="utf-8")
    assert "输入.txt" in local("list_files",{})["files"]
    assert "error" in local("read_file",{"name":"../secret.txt"},2)
    assert "error" in local("shell",{},2)
    assert "error" in local("create_file",{"name":"x.exe","text":"text"},2)
    chat("--remember",PREF)
    assert json.loads(chat("--memory")) == [PREF]
    print("PASS personal workspace, scope, unsupported actions and persistent preference",flush=True)
    with HTTPServer(("127.0.0.1",0),Model) as server:
        thread = Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            chat("--configure",stdin=f"http://127.0.0.1:{server.server_port}/v1\nfixture\n")
            assert "已完成" in chat("--ask","读取输入并新建交班摘要")
            assert len(REQUESTS)==3 and PREF in REQUESTS[0]["messages"][1]["content"]
            assert "交班" in REQUESTS[0]["messages"][0]["content"]
            assert json.loads(REQUESTS[-1]["messages"][-1]["content"])["created"]=="交班.md"
            assert (folder/"交班.md").read_text(encoding="utf-8")==ITEM
            assert "error" in local("create_file",dict(name="交班.md",text="替换"),2)
            assert (folder/"交班.md").read_text(encoding="utf-8")==ITEM
            assert any("sha256" in event[3] for event in json.loads(chat("--history")))
            assert local("recall",{})["memory"] == [PREF]
            env["AUTO_MAKER_MODEL_KEY"]="rejected"
            chat("--ask","认证错误",rc=1)
            env.pop("AUTO_MAKER_MODEL_KEY")
            chat("--ask","缺少密钥",rc=1)
        finally:
            server.shutdown()
            thread.join()
    chat("--forget")
    assert json.loads(chat("--memory")) == []
    assert all(KEY.encode() not in f.read_bytes() for f in folder.parent.rglob("*") if f.is_file())
    other = tmp/"other"
    other.mkdir()
    env.update(HOME=str(other),USERPROFILE=str(other))
    assert json.loads(chat("--history")) == []
    assert local("list_files",{})["total"] == 0
    print("PASS loopback chat, read/write, replay, duplicate protection, auth failure, isolation")
    if outputs:
        outputs.mkdir(exist_ok=True,parents=True)
        for path in (child,child.with_suffix(".zip.sha256")):
            shutil.copyfile(path,outputs/path.name)


if __name__=="__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("archive",type=Path)
    ap.add_argument("--outputs",type=Path)
    args=ap.parse_args()
    with tempfile.TemporaryDirectory(prefix="am-") as temp:
        exercise(Path(temp).resolve(),args.archive,args.outputs)
