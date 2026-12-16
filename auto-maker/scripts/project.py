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
import shutil
import sys
import tempfile
import zipfile
from graphlib import TopologicalSorter
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from harness import overlay
from scenarios import design, validate_cases
from acceptance import accept, outstanding, progress, required, sha
from inputs import PUBLIC, import_sheet, load, names, save, text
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


def new_project(project, answers, spec):
    require(not project.exists() and not project.is_symlink(), "请指定新的工程目录，已有项目不重复初始化")
    mapping = routes()
    items = {k: dict(answer="", accept="", task=[]) for k in mapping}
    if answers:
        import_sheet(answers, items, {k: v[0] for k, v in mapping.items()})
    project.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=project.parent, prefix=".source-") as tmp:
        stage = Path(tmp)/"project"
        stage.mkdir()
        baseline()
        if spec:
            from inputs import read
            data=read(spec)
            require(data.strip(),"SPEC 内容为空")
            (stage/"SPEC.md").write_text(data,encoding="utf-8")
        save(stage/"product.json", dict(base=COMMIT, items=items, tasks={}))
        with (stage/"scope.tsv").open("w", encoding="utf-8-sig", newline="") as fp:
            writer = csv.writer(fp, delimiter="\t")
            writer.writerow(["编号", "问题", "定位候选", "开发与验证建议"])
            for pid, (question, paths, hint) in mapping.items():
                writer.writerow([pid, question, " ".join(paths), hint])
        require(not project.exists(), "目标目录已存在")
        stage.rename(project)
    print(f"{project} · {COUNT} 个上游文件，50 个定位入口。确认计划后再展开源码")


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
        require(task["kind"] in ("change", "reuse", "config", "exclude", "pending"), key)
        text(task["change"], key)
        names(task["depends"], key + ".depends", empty=True)
        require(set(task["depends"]) <= tasks.keys(), f"{key} 前置缺失")
        names(task["checks"], key + ".checks")
        names(task["files"], key + ".files", r".+")
        for path in task["files"]:
            safe(path)
    require(not ({f for t in tasks.values() if t["kind"]=="change" for f in t["files"]} &
                 {f for t in tasks.values() if t["kind"]=="exclude" for f in t["files"]}),"排除文件不能同时修改")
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
    content=data.decode("utf-8","ignore")
    if PUBLIC.search(content):
        from collections import Counter
        with zipfile.ZipFile(ARCHIVE) as z:
            old=z.read(name).decode("utf-8","ignore") if name in z.namelist() else ""
        # Unchanged upstream samples are allowed. Scan all additional occurrences.
        added=Counter(content.splitlines())-Counter(old.splitlines())
        require(not PUBLIC.search("\n".join(added)) and not any("\n" in m.group() for m in PUBLIC.finditer(content)),
                f"变更中疑似有本机路径或凭据 {name}")


def inspect(project, doc, original):
    source = project/"source"
    plain(source)
    declared = {name for t in doc["tasks"].values() for name in t["files"]}
    editable = {name for t in doc["tasks"].values() if t["kind"] == "change" for name in t["files"]}
    result, changes = {}, {}
    seen = set()
    for path in source.rglob("*"):
        plain(path)
        if path.is_file():
            rel=path.relative_to(source).as_posix()
            require(rel in original or rel in overlay() or rel in editable, f"未声明的文件 {rel}，依赖和缓存请放源码树外")
    for name in sorted(original.keys() | declared | overlay().keys()):
        if name not in original and name not in overlay() and not os.path.lexists(source/name):
            continue
        require(name.casefold() not in seen, f"路径大小写冲突 {name}")
        seen.add(name.casefold())
        path = member(source, name)
        data = path.read_bytes()
        default = original.get(name, (0o100644, ""))[0]
        mode = default if os.name == "nt" else (0o100755 if path.stat().st_mode & 0o111 else 0o100644)
        if default==0o120000:
            require(oid(data)==original[name][1],"禁止修改上游链接")
            mode=default
        result[name] = (mode, oid(data))
        if name in overlay() and name not in editable:
            require(data == overlay()[name] and mode == default, f"执行回执基线不匹配，请审查或迁移 {name}")
        if result[name] != original.get(name):
            require(name in editable or name in overlay(), f"改动未关联开发任务 {name}")
            require(Path(name).name.lower() not in ("license", "license.md", "license.txt", "notice", "notice.txt"),
                    f"不得移除或替换原有许可 {name}")
            allowed_change(name, data)
            changes[name] = data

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
        env.update(HOME=temp, USERPROFILE=temp, TMPDIR=temp, TEMP=temp, TMP=temp,
                   PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
        clean=Path(temp)/"source"
        shutil.copytree(project/"source",clean)
        env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env.get("PATH","")
        env["PYTHONPATH"] = os.pathsep.join([str(clean/"src"), str(clean)])
        proc = subprocess.run(command, cwd=clean, env=env, timeout=timeout, check=False)
    require(proc.returncode == 0, f"{name} 未通过，退出 {proc.returncode}")
    save(path, dict(fingerprint=fingerprint, check=name, exit=0,
                    command_sha256=sha(json.dumps(command).encode())))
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


def export(project, version, doc, report, state, preview):
    index, changes, tree, fingerprint = state
    matrix = progress(project, doc, changes, fingerprint)
    checks = {name for task in doc["tasks"].values() for name in task["checks"]}
    incomplete = [key for key, row in matrix.items() if row["needs_code"] or row["missing"]]
    require(preview or not incomplete, f"任务未完成或测试证据过期 {incomplete}。可先生成候选包")
    releases = project/("candidates" if preview else "releases")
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
        from distribution import build
        wheel, deploy = build(stage, package, version, changes, preview)
        pending = outstanding(project, doc, fingerprint, wheel)
        require(preview or not pending, f"缺少匹配当前 wheel 的业务验收 {pending}，先 preview 和 accept")
        save(stage/"receipt.json", dict(harness_sha256=sha((stage/"harness.jsonl").read_bytes()),
            upstream=COMMIT, tree=tree, files=len(index), changed=sorted(changes),
            checks=sorted(checks), fingerprint=fingerprint, sha256=digest, tasks=matrix,
            stage="candidate" if preview else "release", wheel_sha256=wheel,
            package_sha256=sha(deploy.read_bytes()), pending_acceptance=pending))
        stage.rename(dest)
    print(dest/deploy.name, "候选包，未正式验收" if preview else "构建检查通过，按业务范围验收")


def review(project, doc, original, digest, package):
    """Read-only diagnosis. No importing foreign code or extracting untrusted ZIP members."""
    source = project/"source"
    plain(source)
    files = {}
    for path in source.rglob("*"):
        plain(path)
        if path.is_file():
            files[path.relative_to(source).as_posix()] = oid(path.read_bytes())
    changed = {k for k, value in files.items() if original.get(k, (0, None))[1] != value}
    allowed = {n for t in doc["tasks"].values() if t["kind"] == "change" for n in t["files"]}
    standard = {k for k,v in overlay().items() if files.get(k)==oid(v)}
    result = dict(receipts_missing=sorted(overlay().keys()-standard), approved=(project/"approval.json").exists() and
                  load(member(project,"approval.json")) == dict(digest=digest),
                  changed=sorted(changed), outside_plan=sorted(changed-allowed-standard),
                  missing_source=sorted(original.keys()-files.keys()),
                  no_file_change=[k for k,t in doc["tasks"].items() if
                                  t["kind"]=="change" and not (changed-standard).intersection(t["files"])],
                  checks_without_record=sorted({n for t in doc["tasks"].values() for n in t["checks"]
                                                if not (project/"evidence"/(n+".json")).is_file()}))
    if package:
        plain(package)
        result["package_sha256"] = sha(package.read_bytes())
        with zipfile.ZipFile(package) as z:
            result["external_scripts"] = sorted(name for name in z.namelist()
                if "/" not in name and name.endswith((".sh",".ps1",".py")))
        result["recorded_release"] = False
        if (project/"releases").is_dir():
            plain(project/"releases")
            for path in (project/"releases").glob("*/receipt.json"):
                row = load(member(project,path.relative_to(project).as_posix()))
                if row.get("stage")=="release" and row.get("package_sha256")==result["package_sha256"]:
                    result["recorded_release"] = True
    print(json.dumps(result, ensure_ascii=False, indent=2))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["verify", "init", "view", "design", "plan", "approve", "review", "status", "test", "preview", "accept", "export"])
    ap.add_argument("project", type=Path, nargs="?")
    ap.add_argument("--answers", type=Path)
    ap.add_argument("--spec",type=Path)
    ap.add_argument("--path")
    ap.add_argument("--digest")
    ap.add_argument("--check")
    ap.add_argument("--timeout", type=int, default=600)
    ap.add_argument("--version")
    ap.add_argument("--package", type=Path)
    argv = sys.argv[1:]
    cut = argv.index("--") if "--" in argv else len(argv)
    args = ap.parse_args(argv[:cut])
    command = argv[cut+1:]
    require(sys.version_info >= (3,10), "工程管理需要 Python 3.10+")
    require(not command or args.action == "test", "仅 test 接受命令")
    if args.action == "verify":
        print("Git tree", TREE, "文件", len(baseline()), "字节", SIZE)
        return
    if args.action=="view":
        require(args.path in baseline(),"请用 --path 指定 scope.tsv 对应的文件")
        with zipfile.ZipFile(ARCHIVE) as z:
            print(z.read(args.path).decode("utf-8"))
        return
    require(args.project, "需要工程路径")
    project = args.project.absolute()
    if args.action == "init":
        return new_project(project, args.answers, args.spec)
    plain(project)
    doc = load(member(project, "product.json"))
    order, links = validate(doc)
    report = render(doc, order, links)
    original=baseline()
    for task in doc["tasks"].values():
        if task["kind"] in ("reuse","config"):
            require(set(task["files"]) <= original.keys(),"复用或配置项必须对应上游真实文件")
    spec=project/"SPEC.md"
    spec_hash=hashlib.sha256(member(project,"SPEC.md").read_bytes()).hexdigest() if os.path.lexists(spec) else ""
    digest=hashlib.sha256((spec_hash+json.dumps(doc,sort_keys=True)).encode()).hexdigest()
    template = design(doc, links)
    if args.action == "design":
        print(json.dumps(template, ensure_ascii=False, indent=2))
        return
    if args.action != "review" or os.path.lexists(project/"testplan.json"):
        require(os.path.lexists(project/"testplan.json"), "请运行 design 并填写 testplan.json")
        cases = load(member(project,"testplan.json"))
        validate_cases(cases, template)
        changes = {k:sha(v) for k,v in overlay().items()}
        digest = sha((digest+json.dumps([cases,changes],sort_keys=True)).encode())
        report += "\n## 通用执行回执改动\n\n按轮校验权限、调用与回读，延后显示最终答复。非交互确认默认拒绝。\n"
        report += "\n".join("- "+k for k in changes)
        report += "\n\n## 用例设计\n\n"+json.dumps(cases, ensure_ascii=False, indent=2)+"\n"
    if args.action=="review":
        return review(project, doc, original, digest, args.package)
    if args.action in ("preview", "accept", "export"):
        require(re.fullmatch(r"\d{1,8}\.\d{1,8}\.\d{1,8}", args.version or ""), "请指定三段数字 --version")
    if args.action=="plan":
        print(report,"\n计划 SHA-256",digest)
        return
    approved=project/"approval.json"
    if args.action=="approve":
        required(doc)
        require(args.digest==digest,"计划摘要不匹配，请重新审阅")
        require(all(t["kind"]!="pending" for t in doc["tasks"].values()),"有未决任务，先明确范围")
        require(not os.path.lexists(approved) or plain(approved) and approved.is_file(),"拒绝异常批准路径")
        source=project/"source"
        if not os.path.lexists(source):
            with tempfile.TemporaryDirectory(dir=project) as tmp:
                initial=Path(tmp)/"source"
                baseline(initial)
                for name, data in overlay().items():
                    (initial/name).write_bytes(data)
                initial.rename(source)
        else:
            plain(source)
            require(source.is_dir() and approved.exists(),"拒绝接管外部源码")
            require((source/"src/openharness/engine/receipts.py").is_file(),
                    "旧版项目请新建独立目录，确认后合并业务差异，保留原件")
        save(approved,dict(digest=digest))
        print("已记录确认。仅修改 change 范围内的文件。")
        return
    require(approved.exists() and load(member(project,"approval.json"))==dict(digest=digest),
            "方案尚未确认或已变化，请重新提交计划并取得确认")
    state = inspect(project, doc, original)
    state=(*state[:3],hashlib.sha256((digest+state[3]).encode()).hexdigest())
    checks = {name for task in doc["tasks"].values() for name in task["checks"]}
    if args.action == "status":
        rows = progress(project, doc, state[1], state[-1])
        print(json.dumps(dict(changed=sorted(state[1]), tree=state[2], tasks=rows,
                              business_checks=required(doc)), ensure_ascii=False, indent=2))
    if args.action == "test":
        require(args.check in checks and args.timeout > 0, "请指定有效 --check 和正超时秒数")
        evidence(project, args.check, command, state[-1], args.timeout)
    if args.action == "accept":
        accept(project, doc, state, args.check, args.version, args.timeout)
    if args.action in ("preview", "export"):
        export(project, args.version, doc, report, state, args.action == "preview")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError,
            zipfile.BadZipFile, RuntimeError) as exc:
        sys.exit(f"完整工程操作停止。{exc}")
