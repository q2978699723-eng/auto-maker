"""Whole-tree projects. The model edits source. This driver verifies scope and test evidence."""
from __future__ import annotations

import argparse
import csv
import difflib
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import zipfile
from graphlib import TopologicalSorter
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from engineer import PUBLIC, import_sheet, load, names, save, text
from snapshot import ARCHIVE, COMMIT, COUNT, ROOT, SIZE, TREE, member, oid, plain, put, require, safe, tree_id, verify

REF = ROOT / "references"


def routes():
    questions = load(REF/"questions.json")
    with (REF/"host-map.tsv").open(encoding="utf-8") as fp:
        reader = csv.reader(fp, delimiter="\t")
        next(reader)
        rows = list(reader)
    require([r[0] for r in rows] == [f"P{i:02}" for i in range(1, 51)] == list(questions),
            "问题与源码索引不一致")
    return {pid: (questions[pid], paths.split(), hint) for pid, paths, hint in rows}


def baseline(target=None):
    index = verify(target=target)
    for pid, (_, paths, _) in routes().items():
        require(set(paths) <= index.keys(), f"失效的模块路径 {pid}")
    return index


def new_project(project, answers):
    require(not project.exists() and not project.is_symlink(), "请指定新的工程目录，已有项目不重复初始化")
    mapping = routes()
    items = {k: dict(answer="", accept="", task=[]) for k in mapping}
    if answers:
        import_sheet(answers, items, {k: v[0] for k, v in mapping.items()})
    project.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=project.parent, prefix=".source-") as tmp:
        stage = Path(tmp)/"project"
        stage.mkdir()
        baseline(stage/"source")
        save(stage/"product.json", dict(base=COMMIT, items=items, tasks={}))
        with (stage/"scope.tsv").open("w", encoding="utf-8-sig", newline="") as fp:
            writer = csv.writer(fp, delimiter="\t")
            writer.writerow(["编号", "问题", "定位候选", "开发与验证建议"])
            for pid, (question, paths, hint) in mapping.items():
                writer.writerow([pid, question, " ".join(paths), hint])
        require(not project.exists(), "目标目录已存在")
        stage.rename(project)
    print(f"{project} · {COUNT} 文件，{SIZE} 字节，50 个定义入口")


def validate(doc):
    require(set(doc) == {"base", "items", "tasks"} and doc["base"] == COMMIT, "工程基线不匹配")
    items, tasks = doc["items"], doc["tasks"]
    scope = routes()
    require(items.keys() == scope.keys(), f"P 编号不匹配 {items.keys() ^ scope.keys()}")
    names(list(tasks), "tasks")
    links = {key: [] for key in tasks}
    for pid in scope:
        row = items[pid]
        require(set(row) == {"answer", "accept", "task"}, pid)
        for field in ("answer", "accept"):
            text(row[field], pid + " " + field)
        names(row["task"], pid + " task")
        for key in row["task"]:
            require(key in tasks, f"{pid} 未知任务 {key}")
            links[key].append(pid)
    for key, task in tasks.items():
        require(set(task) == {"kind", "change", "depends", "files", "checks"} and links[key],
                f"任务缺字段或未关联定义 {key}")
        require(task["kind"] in ("change", "reuse", "exclude"), key)
        text(task["change"], key)
        names(task["depends"], key + ".depends", empty=True)
        require(set(task["depends"]) <= tasks.keys(), f"{key} 前置缺失")
        names(task["checks"], key + ".checks")
        names(task["files"], key + ".files", r".+")
        for path in task["files"]:
            safe(path)
    return list(TopologicalSorter({k: v["depends"] for k, v in tasks.items()}).static_order()), links


def render(doc, order, links):
    rows = ["# 工程任务", "", "基线 " + COMMIT]
    for key in order:
        task = doc["tasks"][key]
        rows += ["", f"## {key} · {task['kind']} · {task['change']}", ""]
        for field, title in (("depends", "依赖"), ("files", "实际文件"), ("checks", "验证")):
            rows.extend([title + "　" + (", ".join(task[field]) or "无"), ""])
        for pid in links[key]:
            item = doc["items"][pid]
            rows.append(f"- {pid}　{item['answer']}　验收为 {item['accept']}")
    return "\n".join(rows) + "\n"


def allowed_change(name, data):
    lower = name.lower().split("/")
    require(not (set(lower) & {".venv", "node_modules", "__pycache__", ".ssh", ".aws", ".codex"}),
            f"禁止本机资源 {name}")
    require(not lower[-1].startswith(".env") and not lower[-1].endswith((".pem", ".key", ".sqlite", ".db", ".pyc", ".log")),
            f"禁止私有文件 {name}")
    require(len(data) <= 32 * 1024 * 1024, f"变更文件超过 32 MiB，请独立核对并交付 {name}")
    require(not PUBLIC.search(data.decode("utf-8", "ignore")), f"变更中疑似有本机路径或凭据 {name}")


def inspect(project, doc, original):
    source = project/"source"
    plain(source)
    declared = {name for t in doc["tasks"].values() for name in t["files"]}
    editable = {name for t in doc["tasks"].values() if t["kind"] == "change" for name in t["files"]}
    result, changes = {}, {}
    seen = set()
    for name in sorted(original.keys() | declared):
        require(name.casefold() not in seen, f"路径大小写冲突 {name}")
        seen.add(name.casefold())
        path = member(source, name)
        data = path.read_bytes()
        default = original.get(name, (0o100644, ""))[0]
        mode = default if os.name == "nt" else (0o100755 if path.stat().st_mode & 0o111 else 0o100644)
        result[name] = (mode, oid(data))
        if result[name] != original.get(name):
            require(name in editable, f"改动未关联开发任务 {name}")
            require(Path(name).name.lower() not in ("license", "license.md", "license.txt", "notice", "notice.txt"),
                    f"不得移除或替换原有许可 {name}")
            allowed_change(name, data)
            changes[name] = data
    require(changes, "没有产生源码变更，不能交付空改造")
    for key, task in doc["tasks"].items():
        if task["kind"] == "change":
            require(changes.keys() & set(task["files"]), f"任务 {key} 无实际变更")
    require(any(t["kind"] == "change" for t in doc["tasks"].values()), "需要至少一个实际改造任务")
    tree = tree_id(result)
    fingerprint = hashlib.sha256((tree + json.dumps(doc, sort_keys=True)).encode()).hexdigest()
    return result, changes, tree, fingerprint


def evidence(project, name, command, fingerprint, timeout):
    require(command, "请显式指定已审阅的测试命令，不从产品定义执行命令")
    records = project/"evidence"
    records.mkdir(exist_ok=True)
    plain(records)
    path = records/(name + ".json")
    require(not path.is_symlink(), "拒绝证据链接")
    if path.exists():
        plain(path)
        path.unlink()
    with tempfile.TemporaryDirectory(prefix="host-check-") as temp:
        allowed = {"PATH", "LANG", "LANGUAGE", "LC_ALL", "LC_CTYPE", "SYSTEMROOT", "COMSPEC",
                   "PATHEXT", "WINDIR", "PROGRAMFILES", "PROGRAMFILES(X86)", "SYSTEMDRIVE"}
        env = {k: v for k,v in os.environ.items() if k.upper() in allowed}
        env.update(HOME=temp, USERPROFILE=temp, HERMES_HOME=str(Path(temp)/"profile"),
                   HERMES_RUNTIME_DIR=str(Path(temp)/"runtime"), TMPDIR=temp, TEMP=temp, TMP=temp,
                   PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
        proc = subprocess.run(command, cwd=project/"source", env=env, timeout=timeout, check=False)
    require(proc.returncode == 0, f"{name} 未通过，退出 {proc.returncode}")
    save(path, dict(fingerprint=fingerprint, check=name, exit=0))
    print(f"{name} 退出 0，已记录 {fingerprint}")


def diff(changes):
    with zipfile.ZipFile(ARCHIVE) as z:
        known = set(z.namelist())
        for name, data in sorted(changes.items()):
            old = z.read(name) if name in known else b""
            try:
                if b"\0" in data or b"\0" in old:
                    yield f"Binary {name}\n"
                    continue
                lines = difflib.unified_diff(old.decode().splitlines(True), data.decode().splitlines(True),
                                             "a/"+name if name in known else "/dev/null", "b/"+name)
                for line in lines:
                    yield line if line.endswith("\n") else line + "\n\\ No newline at end of file\n"
            except UnicodeDecodeError:
                yield f"Binary {name}\n"


def export(project, version, checks, report, state):
    index, changes, tree, fingerprint = state
    require(re.fullmatch(r"\d{1,8}\.\d{1,8}\.\d{1,8}", version), "版本需用三段数字")
    for key in checks:
        record = load(member(project, "evidence/"+key+".json"))
        require(record == dict(fingerprint=fingerprint, check=key, exit=0), f"{key} 证据过期，请复测")
    releases = project/"releases"
    releases.mkdir(exist_ok=True)
    plain(releases)
    dest = releases/version
    require(not dest.exists(), "已有该版本，请升版")
    with tempfile.TemporaryDirectory(dir=releases, prefix=".export-") as tmp:
        stage = Path(tmp)/"candidate"
        stage.mkdir()
        package = stage/("source-"+version+".zip")
        # Read pristine bytes from the trusted baseline, not any unrelated project files.
        with zipfile.ZipFile(ARCHIVE) as src, zipfile.ZipFile(package, "w") as z:
            for name, (mode, digest) in sorted(index.items()):
                data = changes[name] if name in changes else src.read(name)
                require(oid(data) == digest, name)
                put(z, name, mode, data)
        with zipfile.ZipFile(package) as z:
            require(not z.testzip() and len(z.infolist()) == len(index), "ZIP 读回失败")
        digest = hashlib.sha256(package.read_bytes()).hexdigest()
        (stage/(package.name+".sha256")).write_text(digest+"  "+package.name+"\n",encoding="utf-8")
        (stage/"tasks.md").write_bytes(report.encode())
        (stage/"source.diff").write_bytes("".join(diff(changes)).encode())
        save(stage/"receipt.json", dict(upstream=COMMIT, tree=tree, files=len(index), changed=sorted(changes),
                                        checks=sorted(checks), fingerprint=fingerprint, sha256=digest))
        stage.rename(dest)
    print(dest/package.name, len(index), digest)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["verify", "init", "plan", "status", "test", "export"])
    ap.add_argument("project", type=Path, nargs="?")
    ap.add_argument("--answers", type=Path)
    ap.add_argument("--check")
    ap.add_argument("--timeout", type=int, default=600)
    ap.add_argument("--version")
    argv = sys.argv[1:]
    cut = argv.index("--") if "--" in argv else len(argv)
    args = ap.parse_args(argv[:cut])
    command = argv[cut+1:]
    require(sys.version_info >= (3,10), "工程管理需要 Python 3.10+")
    require(not command or args.action == "test", "仅 test 接受命令")
    if args.action == "verify":
        print("Git tree", TREE, "文件", len(baseline()), "字节", SIZE)
        return
    require(args.project, "需要工程路径")
    project = args.project.absolute()
    if args.action == "init":
        return new_project(project, args.answers)
    plain(project)
    doc = load(member(project, "product.json"))
    order, links = validate(doc)
    report = render(doc, order, links)
    if args.action == "plan":
        print(report)
        return
    original = baseline()
    state = inspect(project, doc, original)
    checks = {name for task in doc["tasks"].values() for name in task["checks"]}
    if args.action == "status":
        print("改动", sorted(state[1]), "待核对测试", sorted(checks), "源码树", state[2])
    if args.action == "test":
        require(args.check in checks and args.timeout > 0, "请指定有效 --check 和正超时秒数")
        evidence(project, args.check, command, state[-1], args.timeout)
    if args.action == "export":
        export(project, args.version or "", checks, report, state)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError,
            zipfile.BadZipFile, RuntimeError) as exc:
        sys.exit(f"完整工程操作停止。{exc}")
