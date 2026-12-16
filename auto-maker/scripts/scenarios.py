"""Build a coverage skeleton from validated requirements, then bind the filled cases."""
from inputs import text
from snapshot import require

FIELDS = ("setup", "input", "expected", "fault", "fallback", "evidence")


def design(doc, links):
    cases = {}
    for name, task in doc["tasks"].items():
        for check in task["checks"]:
            row = cases.setdefault(check, dict(scope={}, **dict.fromkeys(FIELDS, "")))
            row["scope"][name] = dict(items=links[name], files=task["files"])
    return cases


def validate_cases(cases, template):
    require(cases.keys() == template.keys(), "用例与计划不一致，重新运行 design 并合并用例")
    seen = set()
    for name, case in cases.items():
        require(case.keys() == template[name].keys() and case["scope"] == template[name]["scope"],
                f"{name} 对应定义或源码范围已变")
        for field in FIELDS:
            text(case[field], name+"."+field)
        require(case["expected"].strip() != case["fallback"].strip(), f"{name} 正常与异常断言相同")
        signature = tuple(case[k].strip() for k in FIELDS)
        require(signature not in seen, f"{name} 重复用例，需针对任务设计")
        seen.add(signature)
