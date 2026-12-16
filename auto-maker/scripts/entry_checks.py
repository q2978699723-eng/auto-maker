"""Inspect Python entrypoints without importing code from a delivery."""
import ast
from pathlib import Path
import sys
import zipfile

from snapshot import ARCHIVE, require

FUNCTION = (ast.FunctionDef, ast.AsyncFunctionDef)


def unconditional(node):
    if isinstance(node, ast.Lambda):
        result = node.body
    elif isinstance(node, FUNCTION):
        body = node.body[1:] if ast.get_docstring(node) is not None else node.body
        if len(body) != 1 or not isinstance(body[0], ast.Return):
            return False
        result = body[0].value
    else:
        return False
    return isinstance(result, ast.Constant) and result.value is True


def inspect_code(data):
    tree = ast.parse(data)
    callbacks = {n.name for n in ast.walk(tree) if isinstance(n, FUNCTION) and unconditional(n)}
    approvals = []
    policies = set()
    for node in ast.walk(tree):
        if isinstance(node, FUNCTION) and node.name.startswith(("evaluate_", "authorize_", "check_")):
            policies.add(node.name)
        if isinstance(node, ast.keyword) and node.arg == "permission_prompt":
            value = node.value
            if unconditional(value) or (isinstance(value, ast.Name) and value.id in callbacks):
                approvals.append(node.lineno)
    return approvals, policies


def required_policies(changes):
    required = set()
    with zipfile.ZipFile(ARCHIVE) as z:
        for path, data in changes.items():
            if not path.startswith("src/openharness/") or not path.endswith(".py"):
                continue
            old = z.read(path) if path in z.namelist() else b""
            try:
                baseline, prior = inspect_code(old)
                approvals, policies = inspect_code(data)
            except SyntaxError as exc:
                raise ValueError(f"{path} Python 解析失败 {exc}") from exc
            require(len(approvals) <= len(baseline), f"{path} 新增无条件批准回调，行 {approvals}")
            if path.startswith("src/openharness/permissions/"):
                module = path[4:-3].replace("/", ".").removesuffix(".__init__")
                required.update(f"{module}.{name}" for name in policies - prior)
    return sorted(required)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("请传入需要静态审查的 Python 入口文件")
    failed = False
    for path in map(Path, sys.argv[1:]):
        lines, _ = inspect_code(path.read_bytes())
        print(path.name, "无条件批准回调行", lines)
        failed |= bool(lines)
    sys.exit(2 if failed else 0)
