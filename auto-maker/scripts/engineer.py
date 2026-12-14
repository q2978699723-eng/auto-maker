"""P01–P50 -> dependency-ordered tasks -> scoped runtime source -> tested release."""
import argparse
import ast
import csv
import difflib
import json
import keyword
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "assets/engine"
PUBLIC = re.compile(r"(?i)-----BEGIN .*PRIVATE KEY|sk-[a-z0-9_-]{16,}|Bearer\s+[a-z0-9_.-]{10,}|"
                    r"""(?:api[_-]?key|password|token|secret)["']?\s*[:=]\s*["'][^"']{6,}|/Users/|/home/|[a-z]:\\[\\a-z]""")
IDENT = r"[a-z][a-z0-9_]{0,48}"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), "JSON 键重复")
    return obj


def read(path):
    require(not path.is_symlink() and path.is_file(), f"请提供普通文件 {path}")
    return path.read_text(encoding="utf-8-sig")


def load(path):
    return json.loads(read(path), object_pairs_hook=unique)


def save(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def text(value, key):
    require(type(value) is str and 1 <= len(value.strip()) <= 1500 and
            not re.search(r"[\x00-\x1f]|\b(TODO|FIXME|TBD)\b|^(待定|待补充|未知|待填写|[?？.。…-]+)$",
                          value.strip(), re.I), f"{key} 缺失或未定")


def names(seq, key, pattern=IDENT, empty=False):
    require(type(seq) is list and (seq or empty) and
            all(type(x) is str and re.fullmatch(pattern, x) for x in seq)
            and len(set(seq)) == len(seq), f"无效或重复的 {key}")


def validate(doc, questions):
    require(set(doc) == {"items", "tasks"}, "需要 items 与 tasks")
    items, tasks = doc["items"], doc["tasks"]
    require(set(items) == set(questions), "编号缺失或多余 " + str(set(items) ^ set(questions)))
    links = {t: [] for t in tasks}
    extra = dict(P12="ttl", P18="tools", P47="calls", P48="limit")
    for pid in questions:
        item = items[pid]
        keys = {"answer", "accept", "task"} | ({extra[pid]} if pid in extra else set())
        require(set(item) == keys, f"{pid} 需要 {sorted(keys)}")
        for k in ("answer", "accept"):
            text(item[k], pid + " " + k)
        assigned = item["task"] if isinstance(item["task"], list) else [item["task"]]
        names(assigned, pid + ".task")
        for task in assigned:
            require(task in links, f"{pid} 缺少任务 {task}")
            links[task].append(pid)
    for pid, key, low, high in (("P12", "ttl", 1, 2592000), ("P47", "calls", 1, 10000),
                                ("P48", "limit", 64, 65536)):
        v = items[pid][key]
        require(type(v) is int and low <= v <= high, f"{pid} {key} 应在 {low}–{high} 内")
    tools = items["P18"]["tools"]
    require(isinstance(tools, dict), "P18.tools 需要对象")
    names(list(tools), "P18.tools")
    for name, spec in tools.items():
        require(not keyword.iskeyword(name) and name not in {"role_for", "authorize"} and
                set(spec) == {"roles", "fields", "description"}, f"工具定义错误 {name}")
        text(spec["description"], name)
        names(spec["roles"], name + ".roles")
        names(list(spec["fields"]), name + ".fields", empty=True)
        require(set(spec["fields"].values()) <= {"int", "str", "bool"}, "工具参数类型不支持")
    names(list(tasks), "tasks")
    for key, task in tasks.items():
        require(links[key] and set(task) == {"change","depends","targets","tests","kind"} and
                task["kind"] in ("change", "reuse", "exclude"), f"孤立或无效任务 {key}")
        text(task["change"], key)
        names(task["depends"], key + ".depends", empty=True)
        names(task["targets"], key + ".targets", r"(core|actions)\." + IDENT)
        names(task["tests"], key + ".tests", r"[A-Za-z]\w*\.test_\w+")
    order = []
    while len(order) < len(tasks):
        ready = [k for k in tasks if k not in order and set(tasks[k]["depends"]) <= set(order)]
        require(ready, f"依赖循环或前置任务缺失 {sorted(set(tasks)-set(order))}")
        order.extend(ready)
    return order, links


def plan(doc, questions, order, links):
    lines = ["# 工程开发任务", "", "按前置依赖排序。每项验收语义仍需对照真实业务复核。"]
    for key in order:
        t = doc["tasks"][key]
        lines.extend(["", f"## {key} · {t['kind']} · {t['change']}", "",
                      "前置任务　" + (", ".join(t["depends"]) or "无"),
                      "", "实现位置　" + ", ".join(t["targets"]),
                      "", "回归用例　" + ", ".join(t["tests"]), ""])
        for pid in links[key]:
            x = doc["items"][pid]
            lines.append(f"- **{pid} {questions[pid].split('。')[0]}**　{x['answer']}　验收为{x['accept']}")
    return "\n".join(lines) + "\n"


def compile_core(base, items, profile):
    """Replace only the designated function body. Business logic stays editable."""
    node, = [n for n in ast.parse(base).body if isinstance(n, ast.FunctionDef) and n.name == "configure"]
    lines = base.splitlines(keepends=True)
    body = []
    for name, tool in items["P18"]["tools"].items():
        require(not PUBLIC.search(str(tool)), f"请脱敏 {name}")
        body.append(f"    registry.register({name!r}, {tool!r}, actions.{name})\n")
    limits = (profile, items["P12"]["ttl"], items["P47"]["calls"], items["P48"]["limit"])
    body.append(f"    return {limits!r}\n")
    lines[node.lineno:node.end_lineno] = body
    return "".join(lines)


def diff(old, new, name):
    return "".join(difflib.unified_diff(old.splitlines(True), new.splitlines(True),
                                        "a/" + name, "b/" + name))


def build(project, doc, report, pwsh):
    spec = load(project/"agent.json")
    name, version = spec["name"], spec["version"]
    require(re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", name) and
            re.fullmatch(r"\d{1,8}\.\d{1,8}\.\d{1,8}", version), "名称或版本不合法")
    require(not spec.get("resources"), "工程模式额外资源需先扩展清单和测试")
    output = project/"versions"
    require(not output.is_symlink(), "versions 不接受链接")
    output.mkdir(exist_ok=True)
    final = output / version
    require(not final.exists(), "已有同版本成果，请升版，保留旧源码")
    require(pwsh and shutil.which(pwsh), "未找到 PowerShell 7，可用 --pwsh 指定")
    previous = [p for p in output.iterdir() if p.is_dir() and not p.is_symlink()
                and re.fullmatch(r"\d{1,8}\.\d{1,8}\.\d{1,8}", p.name)]
    def semver(v):
        return tuple(map(int, v.split(".")))
    last = max(previous, key=lambda p: semver(p.name), default=None)
    require(not last or semver(last.name) < semver(version), "需要高于上一版的版本号")
    with tempfile.TemporaryDirectory(prefix=".assemble-", dir=output) as temp:
        stage = Path(temp) / "candidate"
        stage.mkdir()
        core = project/"core.py"
        base = read(BASE/"core.py")
        source = compile_core(read(core) if core.exists() else base, doc["items"], name + "-" + version)
        actions = read(project/"actions.py")
        for path, data in (("core.py", source), ("actions.py", actions), ("checks.py", read(project/"checks.py"))):
            require(not PUBLIC.search(data), f"{path} 疑似包含凭据或本机路径")
            compile(data, path, "exec")
            (stage/path).write_bytes(data.encode())
        shutil.copyfile(BASE/"NOTICE.txt", stage/"NOTICE.txt")
        save(stage/"agent.json", spec)
        save(stage/"requirements.json", doc)
        prior = load(last/"requirements.json")["items"] if last else {}
        changed = [k for k, x in doc["items"].items() if prior.get(k) != x]
        source_before = read(last/"core.py") if last else base
        actions_before = read(last/"actions.py") if last else ""
        patch = diff(source_before, source, "core.py") + diff(actions_before, actions, "actions.py")
        report = report.replace("# 工程开发任务", "# 工程开发任务\n\n相对 " +
                                (last.name if last else "内置源码") + " 变更的定义　" +
                                (", ".join(sorted(changed)) or "无"))
        (stage/"tasks.md").write_bytes(report.encode())
        (stage/"source.diff").write_bytes(patch.encode())
        frozen = {p: p.read_bytes() for p in stage.iterdir()}
        home = Path(temp)/"test-home"
        home.mkdir()
        env = dict(os.environ, HOME=str(home), USERPROFILE=str(home))
        subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(ROOT/"scripts/prove.py")],
                       cwd=stage, env=env, check=True, timeout=120)
        proof = load(stage/"proof.json")
        required = {"actions." + key for key in doc["items"]["P18"]["tools"]}
        required.update({"actions.role_for", "actions.authorize", "core.dispatch", "core.build_session_key"})
        missed = required - set().union(*proof.values())
        require(not missed, f"以下实现没有被测试方法执行 {sorted(missed)}")
        for key, task in doc["tasks"].items():
            observed = set()
            for test in task["tests"]:
                require(test in proof, f"{key} 测试未运行 {test}")
                observed.update(proof[test])
            missing = set(task["targets"]) - observed
            require(not missing, f"{key} 对应用例没有执行目标函数 {missing}")
        require(all(p.read_bytes() == b for p,b in frozen.items()), "测试修改了候选源码")
        require(set(stage.iterdir()) == set(frozen) | {stage/"proof.json"}, "测试污染候选目录")
        subprocess.run([str(Path(shutil.which(pwsh)).resolve()), "-NoProfile", "-NonInteractive", "-File", str(ROOT/"scripts/Build-Skill.ps1"),
                        "-Spec", str(stage/"agent.json"), "-EngineDir", str(stage),
                        "-OutDir", str(stage/"dist")], check=True, cwd=stage, timeout=90, stdout=subprocess.PIPE)
        stage.rename(final)
        print(next((final/"dist").rglob("*.zip")))
        print(f"50 项定义，{len(doc['tasks'])} 项任务，{len(proof)} 条实测。成果目录 {final}")


def import_sheet(path, items, questions):
    with path.open(encoding="utf-8-sig", newline="") as fp:
        rows = csv.DictReader(fp)
        require(rows.fieldnames == ["编号","业务问题","业务答案","验收预期"], "请使用包内 CSV 列名")
        seen = set()
        for row in rows:
            pid = row["编号"].strip()
            require(pid in questions and pid not in seen and None not in row
                    and row["业务问题"] == questions[pid], f"请检查行与编号 {pid}")
            seen.add(pid)
            items[pid].update(answer=" ".join(row["业务答案"].splitlines()).strip(),
                              accept=" ".join(row["验收预期"].splitlines()).strip())
        require(seen == set(questions), "CSV 行不全")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["init", "plan", "build"])
    parser.add_argument("project", type=Path)
    parser.add_argument("--pwsh", default=shutil.which("pwsh"))
    parser.add_argument("--answers", type=Path, help="init 时导入 50 项 UTF-8 CSV")
    args = parser.parse_args()
    require(not args.answers or args.command == "init", "--answers 仅供 init 使用")
    require(sys.version_info >= (3, 10), "需要 Python 3.10+")
    project = args.project.resolve()
    questions = load(ROOT/"references/questions.json")
    file = project/"requirements.json"
    if args.command == "init":
        project.mkdir(parents=True, exist_ok=True)
        require(not file.exists() and not file.is_symlink(), "已存在需求，保留原件")
        items = {k: dict(answer="", accept="", task="") for k in questions}
        for pid, key in (("P12", "ttl"), ("P18", "tools"), ("P47", "calls"), ("P48", "limit")):
            items[pid][key] = {} if pid == "P18" else None
        if args.answers:
            import_sheet(args.answers, items, questions)
        save(file, dict(items=items, tasks={}))
        print(file)
        return
    doc = load(file)
    report = plan(doc, questions, *validate(doc, questions))
    if args.command == "plan":
        print(report)
    else:
        build(project, doc, report, args.pwsh)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, TypeError, KeyError, AttributeError, SyntaxError, subprocess.SubprocessError) as exc:
        sys.exit(f"工程构建停止，既有版本保留。{exc}")
