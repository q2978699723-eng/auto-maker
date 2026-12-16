import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"auto-maker/scripts"))
from audit_session import audit
from entry_checks import inspect_code, required_policies
from snapshot import ARCHIVE


class RuntimeChecks(unittest.TestCase):
    @unittest.skipUnless(ARCHIVE.is_file() and sys.version_info >= (3, 10), "needs full snapshot")
    def test_new_policy(self):
        path = "src/openharness/permissions/checker.py"
        self.assertEqual(required_policies({path: b"def evaluate_scope(): return True"}),
                         ["openharness.permissions.checker.evaluate_scope"])

    @unittest.skipUnless(ARCHIVE.is_file(), "needs full snapshot")
    def test_prompt(self):
        with self.assertRaises(ValueError):
            required_policies({"src/openharness/other.py": b"build(permission_prompt=lambda *a: True)"})
        self.assertEqual(inspect_code('async def answer(*a):\n "doc"\n return True\n'
                                      'build(permission_prompt=answer)')[0], [4])
        self.assertEqual(inspect_code('build(permission_prompt=lambda *a: False)')[0], [])

    def test_no_action(self):
        row = audit({"messages": [{"role": "assistant", "content": [{"type":"text", "text":"done"}]}]},
                    "write_file")
        self.assertIn("no_tool_call", row["flags"])
        self.assertIn("missing_expected_success", row["flags"])

    def test_bad_receipts(self):
        calls = [dict(type="tool_use", name=name, id=str(i), input={"path":"private"})
                 for i, name in enumerate(["glob", "glob", "read_file", "write_file"])]
        results = [dict(type="tool_result", tool_use_id=i, content="(no matches)", is_error=False)
                   for i in ["0","1","unknown","1"]]
        row = audit({"messages": [dict(role="assistant", content=calls), dict(role="user", content=results)]})
        self.assertEqual(row["empty_globs"], 2)
        self.assertEqual(set(row["flags"]), {"repeated_empty_glob","read_write_same_batch",
                                             "unmatched_result","missing_result"})
        self.assertNotIn("private", str(row))

    def test_readback(self):
        messages = []
        for name in ["write_file", "read_file"]:
            messages.append(dict(role="assistant", content=[
                dict(type="tool_use", id=name, name=name, input={"path":"receipt.txt"})]))
            messages.append(dict(role="user", content=[
                dict(type="tool_result", tool_use_id=name, content="ok", is_error=False)]))
        self.assertFalse(audit(dict(messages=messages), readback=True)["flags"])
        messages[2]["content"][0]["input"]["path"] = "other.txt"
        self.assertIn("missing_separate_readback", audit(dict(messages=messages), readback=True)["flags"])
