"""Track partial work, then verify task-specific checks against an installed candidate."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from harness import business_changes
from inputs import load, save
from snapshot import member, plain, require


def sha(data):
    return hashlib.sha256(data).hexdigest()


def record(root, relative):
    if not os.path.lexists(root / relative):
        return {}
    return load(member(root, relative))


def progress(project, doc, changes, fingerprint):
    changes = business_changes(changes)
    result = {}
    for key, task in doc["tasks"].items():
        changed = sorted(set(changes).intersection(task["files"]))
        missing = []
        for check in task["checks"]:
            row = record(project, f"evidence/{check}.json")
            if not (row.get("fingerprint") == fingerprint and row.get("exit") == 0
                    and row.get("check") == check and row.get("command_sha256")):
                missing.append(check)
        result[key] = dict(kind=task["kind"], changed=changed, missing=missing,
                           needs_code=task["kind"] == "change" and not changed,
                           items=[pid for pid, row in doc["items"].items() if key in row["task"]])
    return result


def required(doc):
    checks = {}
    for task, row in doc["tasks"].items():
        if row["kind"] in ("config", "change", "reuse"):
            for name in row["checks"]:
                require(name not in checks, f"实施任务不能共用同一验收名 {name}")
                checks[name] = task
    return checks


def case_file(project, name):
    return member(project, f"cases/{name}.py")


def run_case(install, case, output):
    """The reviewed case supplies check(), returning (expected, observed)."""
    sys.path.insert(0, str(install))
    import openharness
    require(Path(openharness.__file__).resolve().is_relative_to(install), "验收环境加载了其他版本")
    suite = runpy.run_path(str(case))
    hits = set()

    def trace(frame, event, arg):
        if event != "call" or frame.f_code.co_name.startswith("<"):
            return
        module = frame.f_globals.get("__name__", "")
        if module.startswith(("openharness.", "ohmo.")):
            source = Path(frame.f_code.co_filename)
            if source.is_relative_to(install):
                hits.add(source.relative_to(install).as_posix())

    evidence = {}
    for key in ("check", "fallback"):
        hits.clear()
        require(callable(suite.get(key)), f"缺少业务用例 {key}()")
        sys.setprofile(trace)
        try:
            expected, observed = suite[key]()
        finally:
            sys.setprofile(None)
        require(hits, f"{key} 未调用已安装的候选程序")
        require(expected is not None and type(observed) is type(expected) and observed == expected,
                f"{key} 业务预期和实测结果不一致")
        evidence[key] = sorted(hits)
    save(output, evidence)


def accept(project, doc, state, name, version, timeout):
    require(name in required(doc) and timeout > 0, "请指定实施任务的 --check 和正超时秒数")
    folder = project / "acceptance"
    folder.mkdir(exist_ok=True)
    plain(folder)
    proof = folder / f"{name}.json"
    if os.path.lexists(proof):
        member(folder, proof.name).unlink()
    case = case_file(project, name)
    data = case.read_bytes()
    candidate = member(project, f"candidates/{version}/candidate-{version}.zip")
    meta = load(member(project, f"candidates/{version}/receipt.json"))
    require(meta["fingerprint"] == state[-1] and meta["package_sha256"] == sha(candidate.read_bytes()),
            "候选包与当前版本不一致，请重新 preview")
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        env = {k: v for k, v in os.environ.items() if k.upper() in {
            "PATH", "SYSTEMROOT", "COMSPEC", "PATHEXT", "WINDIR", "LANG", "LC_ALL", "SYSTEMDRIVE"}}
        env.update(HOME=tmp, USERPROFILE=tmp, TEMP=tmp, TMPDIR=tmp, TMP=tmp, PYTHONUTF8="1")
        with zipfile.ZipFile(candidate) as z:
            names = [n for n in z.namelist() if n.endswith(".whl")]
            require(len(names) == 1 and Path(names[0]).name == names[0], "候选包内 wheel 异常")
            wheel = work / names[0]
            wheel.write_bytes(z.read(names[0]))
        digest = sha(wheel.read_bytes())
        require(digest == meta["wheel_sha256"], "wheel 校验失败")
        install = work / "installed"
        subprocess.run([sys.executable, "-I", "-m", "pip", "install", "--no-deps", "--no-index",
                        "--no-compile", "--no-cache-dir", "--target", str(install), str(wheel)],
                       cwd=work, env=env, timeout=timeout, check=True)
        test = work / "scenario.py"
        test.write_bytes(data)
        output = work / "modules.json"
        subprocess.run([sys.executable, "-I", "-B", str(Path(__file__).resolve()), str(install),
                        str(test), str(output)], cwd=work, env=env, timeout=timeout, check=True)
        hits = load(output)
    task = required(doc)[name]
    eligible = {p[4:] for p in doc["tasks"][task]["files"] if p.startswith("src/openharness/")
                and p.endswith(".py") and (p in business_changes(state[1]) or doc["tasks"][task]["kind"] != "change")}
    if eligible:
        require(all(eligible.intersection(v) for v in hits.values()), "正常或异常验收没有经过该任务的目标模块")
    save(proof, dict(check=name, task=task, fingerprint=state[-1], case_sha256=sha(data),
                     wheel_sha256=digest, modules=hits))
    print(f"{name} 业务用例通过，候选 wheel {digest}")


def outstanding(project, doc, fingerprint, wheel):
    missing = []
    for name, task in required(doc).items():
        row = record(project, f"acceptance/{name}.json")
        if (not wheel or row.get("fingerprint") != fingerprint or row.get("wheel_sha256") != wheel
                or row.get("task") != task or row.get("check") != name or set(row.get("modules") or ()) != {"check", "fallback"}
                or not (project / f"cases/{name}.py").is_file()
                or row.get("case_sha256") != sha(case_file(project, name).read_bytes())):
            missing.append(name)
    return missing


if __name__ == "__main__":
    run_case(*map(Path, sys.argv[1:]))
