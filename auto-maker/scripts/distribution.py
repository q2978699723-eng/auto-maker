"""Build in a clean source directory, then check a wheel without publishing it."""
from pathlib import Path
import hashlib
import os
import subprocess
import sys
import tempfile
import zipfile

from snapshot import require


def build(stage, archive, version, changes):
    with tempfile.TemporaryDirectory() as tmp:
        work=Path(tmp)
        src=work/"source"
        with zipfile.ZipFile(archive) as z:
            z.extractall(src)
        env={k:v for k,v in os.environ.items() if k.upper() in {
            "PATH","SYSTEMROOT","COMSPEC","PATHEXT","WINDIR","LANG","LC_ALL","SYSTEMDRIVE"}}
        env.update(HOME=tmp,USERPROFILE=tmp,TEMP=tmp,TMPDIR=tmp,TMP=tmp,PYTHONUTF8="1")
        subprocess.run([sys.executable,"-I","-B","-m","hatchling","build","-t","wheel","-d",str(work/"dist")],
                       cwd=src,env=env,timeout=180,check=True)
        wheels=list((work/"dist").glob("*.whl"))
        require(len(wheels)==1,"需要唯一的 wheel 文件")
        wheel=wheels[0]
        with zipfile.ZipFile(wheel) as z:
            require(not z.testzip(),"wheel 校验失败")
            for name in ("openharness/cli.py","openharness/engine/query.py","ohmo/cli.py",
                         "openharness/_frontend/package.json","openharness/_frontend/src/App.tsx"):
                require(name in z.namelist(),f"缺少原生组件 {name}")
            for path,content in changes.items():
                if path.startswith("src/openharness/"):
                    path=path[4:]
                elif path.startswith("frontend/terminal/"):
                    path=path.replace("frontend/terminal/","openharness/_frontend/",1)
                elif not path.startswith("ohmo/"):
                    require(path.startswith(("tests/","docs/")) or path in ("pyproject.toml","README.md","CHANGELOG.md"),
                            f"非标准运行文件 {path} 需要显式加入交付清单，不能只发 wheel")
                    continue
                require(path in z.namelist() and z.read(path)==content,f"改动没有进入 wheel {path}")
        deploy=stage/f"deploy-{version}.zip"
        sha=hashlib.sha256(wheel.read_bytes()).hexdigest()
        guide=f"""# OpenHarness · {version}

在新的虚拟环境中安装本目录的 wheel。需要 Python 3.10+、Node.js 22、npm 和依赖下载网络。
定制包保留原命令和上游 Python 包名，避免在其他助手的环境里安装或用 PyPI 版覆盖。
本机运行向导配置模型，不要发送密钥给开发者。现有用户配置可能被复用。

## macOS / Linux / WSL

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install ./{wheel.name}
oh setup
oh
```

## Windows PowerShell

```powershell
py -3 -m venv .venv
.\\.venv\\Scripts\\python.exe -m pip install .\\{wheel.name}
.\\.venv\\Scripts\\openh.exe setup
.\\.venv\\Scripts\\openh.exe
```

打开可信项目后核验当前目录和一个可回读的测试任务。首次 TUI 启动可能需下载 npm 依赖。
升级用新的虚拟环境。回退时使用旧环境。卸载在对应环境运行 python -m pip uninstall openharness-ai。
"""
        with zipfile.ZipFile(deploy,"w",compression=zipfile.ZIP_DEFLATED) as z:
            z.write(wheel,wheel.name)
            z.writestr("README.md",guide)
            z.writestr("SHA256SUMS",sha+"  "+wheel.name+"\n")
            z.write(src/"LICENSE","LICENSE")
        with zipfile.ZipFile(deploy) as z:
            require(not z.testzip() and hashlib.sha256(z.read(wheel.name)).hexdigest()==sha,"部署包回读失败")
        deploy.with_suffix(".zip.sha256").write_text(hashlib.sha256(deploy.read_bytes()).hexdigest()+"  "+deploy.name+"\n",encoding="utf-8")
        print(deploy.name)
