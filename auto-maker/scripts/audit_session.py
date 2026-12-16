"""Read a local OpenHarness transcript. Emit counts and warnings only, never arguments."""
import argparse
from collections import Counter
import json
from pathlib import Path


def audit(session, expected=None, readback=False):
    calls, finished = {}, set()
    errors, ok, misses = Counter(), Counter(), Counter()
    flags = set()
    matched = []
    last_write = None
    confirmed = False
    for turn, message in enumerate(session["messages"]):
        content = message["content"]
        if not isinstance(content, list):
            continue
        names = [b["name"] for b in content if b.get("type") == "tool_use"]
        if "read_file" in names and "write_file" in names:
            flags.add("read_write_same_batch")
        for block in content:
            if block.get("type") == "tool_use" and message["role"] == "assistant":
                key = block["id"]
                if key in calls:
                    flags.add("duplicate_id")
                calls[key] = (turn, block["name"], block.get("input", {}))
            elif block.get("type") == "tool_result":
                key = block["tool_use_id"]
                if key not in calls or key in finished or calls[key][0] >= turn or message["role"] != "user":
                    flags.add("unmatched_result")
                    continue
                finished.add(key)
                _, name, args = calls[key]
                if block.get("is_error") is not False:
                    errors[name] += 1
                    continue
                if name == "glob" and str(block.get("content", "")).strip() == "(no matches)":
                    signature = json.dumps(args, sort_keys=True)
                    misses[signature] += 1
                    if misses[signature] > 1:
                        flags.add("repeated_empty_glob")
                    continue
                if name == "write_file":
                    last_write = (turn, args.get("path"))
                    confirmed = False
                if name == "read_file" and last_write and calls[key][0] > last_write[0]:
                    if last_write[1] and args.get("path") == last_write[1]:
                        confirmed = True
                ok[name] += 1
                matched.append(name)
    if readback and not confirmed:
        flags.add("missing_separate_readback")
    if not calls:
        flags.add("no_tool_call")
    if calls.keys() - finished:
        flags.add("missing_result")
    if expected and expected not in matched:
        flags.add("missing_expected_success")
    return dict(calls=len(calls), results=len(finished), successful_results=dict(ok),
                errors=dict(errors), empty_globs=sum(misses.values()), flags=sorted(flags))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("session", type=Path)
    parser.add_argument("--expect", help="Require a successful receipt for this tool")
    parser.add_argument("--readback", action="store_true", help="Require a later read_file for the last successful write_file path")
    args = parser.parse_args()
    report = audit(json.loads(args.session.read_text(encoding="utf-8")), args.expect, args.readback)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    raise SystemExit(2 if report["flags"] or report["errors"] or report["empty_globs"] else 0)
