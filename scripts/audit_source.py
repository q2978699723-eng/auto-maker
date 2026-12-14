"""Compare the local port with pinned source files. No remote code is executed."""
import ast
import hashlib
from pathlib import Path
import sys

PIN = "0d1146454c1f98757ec420f14ab480c29dc8367e"
SOURCES = {
    "tools/registry.py": ("0e45082a275576bdb8e2cbcff7b4f1320a35b598ad2da0b302375be15bd41874",
                          ["_bound_error_text", "_bound_json_error_result", "tool_error",
                           "_kwargs_accepted_by", "_definition", "_normalize_handler_result"]),
    "gateway/session.py": ("e8a88b679dbaa3e288b617b769870cb110debb6b355b5d5714da14fac11ba533",
                           ["_session_key_namespace"]),
}
ROOT = Path(__file__).resolve().parents[1]/"auto-maker/assets/engine"


def functions(data):
    return {n.name: ast.dump(n) for n in ast.walk(ast.parse(data)) if isinstance(n, ast.FunctionDef)}


if __name__ == "__main__":
    base = Path(sys.argv[1])
    port = functions((ROOT/"core.py").read_bytes())
    for file, (digest, names) in SOURCES.items():
        source = (base/file).read_bytes().replace(b"\r\n", b"\n")
        if hashlib.sha256(source).hexdigest() != digest:
            sys.exit(f"{file} does not match {PIN}")
        original = functions(source)
        for name in names:
            if original[name] != port[name]:
                sys.exit(f"review changed function {file} {name}")
        print(file, digest, len(names), "matching functions")
    notice = (ROOT/"NOTICE.txt").read_text(encoding="utf-8")
    if PIN not in notice or (base/"LICENSE").read_text(encoding="utf-8").strip() not in notice:
        sys.exit("Check notice")
    print("notice OK")
