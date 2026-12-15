"""Shared product input validation."""
import csv
import json
import re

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


