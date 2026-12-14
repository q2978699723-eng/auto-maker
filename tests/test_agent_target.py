"""Agent target: scaffold / lint / verify.

运行：PYTHONPATH=src python -m unittest discover -s tests -v
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from auto_maker.agent_target import (
    lint_agent_dir,
    scaffold_agent,
    verify_agent_dir,
)
from auto_maker.lint import ERROR, WARN


class AgentTargetTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="auto-maker-plugin-")
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def test_scaffold_and_lint_clean(self) -> None:
        out = scaffold_agent("demo-bank", None, self.tmp, modules=["tools", "guard"])
        self.assertTrue((out / "plugin.yaml").is_file())
        self.assertTrue((out / "__init__.py").is_file())
        self.assertTrue((out / "tools.py").is_file())
        self.assertTrue((out / "guard.py").is_file())

        text = (out / "plugin.yaml").read_text(encoding="utf-8")
        self.assertIn("name: demo-bank", text)
        self.assertIn("# spec-version: v0.1", text)
        self.assertIn("demo_bank_lookup", text)

        init = (out / "__init__.py").read_text(encoding="utf-8")
        self.assertIn("ctx.register_tool", init)
        self.assertIn('ctx.register_hook("pre_tool_call", guard)', init)

        findings = lint_agent_dir(out)
        errors = [f for f in findings if f.level == ERROR]
        self.assertEqual(errors, [], findings)

    def test_lint_rejects_private_import(self) -> None:
        out = scaffold_agent("demo-bank", None, self.tmp, modules=["tools"])
        with (out / "tools.py").open("a", encoding="utf-8") as fh:
            fh.write("\nfrom agent.secret_scope import get_secret\n")
        findings = lint_agent_dir(out)
        codes = {f.code for f in findings if f.level == ERROR}
        self.assertIn("agent-private-import", codes)

    def test_lint_rejects_bad_schema(self) -> None:
        out = scaffold_agent("demo-bank", None, self.tmp, modules=["tools"])
        (out / "__init__.py").write_text(
            "def register(ctx):\n"
            "    ctx.register_tool(name='x', toolset='t',\n"
            "        schema={'name': 'x', 'description': 'd', 'parameters': []},\n"
            "        handler=lambda args, **kw: '{}')\n",
            encoding="utf-8",
        )
        findings = lint_agent_dir(out)
        codes = {f.code for f in findings if f.level == ERROR}
        self.assertIn("agent-bad-schema", codes)

    def test_lint_warns_without_cases(self) -> None:
        out = scaffold_agent("demo-bank", None, self.tmp, modules=["tools"])
        (out / "cases.yaml").unlink()
        findings = lint_agent_dir(out)
        codes = {f.code for f in findings if f.level == WARN}
        self.assertIn("agent-cases-missing", codes)

    def test_verify_passes_without_pytest(self) -> None:
        out = scaffold_agent("demo-bank", None, self.tmp, modules=["tools", "guard"])
        results = verify_agent_dir(out, timeout=60)
        by_name = {r.name: r for r in results}
        self.assertTrue(by_name["lint"].ok, by_name["lint"].detail)
        self.assertTrue(by_name["smoke"].ok, by_name["smoke"].detail)
        tests_result = by_name.get("pytest") or by_name.get("tests-stdlib")
        self.assertIsNotNone(tests_result)
        self.assertTrue(tests_result.ok or tests_result.skipped, tests_result.detail)

    def test_json_helper_is_accepted(self) -> None:
        out = scaffold_agent("demo-bank", None, self.tmp, modules=["tools"])
        (out / "tools.py").write_text(
            "import json\n"
            "def _dumps(payload):\n"
            "    return json.dumps(payload, ensure_ascii=False)\n"
            "def handler(args, **kw):\n"
            "    return _dumps({'ok': True})\n"
            "TOOLS = [{'name': 'x', 'schema': {'name': 'x', 'description': 'd', "
            "'parameters': {'type': 'object'}}, 'handler': handler}]\n",
            encoding="utf-8",
        )
        findings = lint_agent_dir(out)
        codes = {f.code for f in findings if f.level == WARN}
        self.assertNotIn("agent-handler-not-json", codes)

    def test_pure_allow_guard_is_accepted(self) -> None:
        out = scaffold_agent("demo-bank", None, self.tmp, modules=["tools", "guard"])
        (out / "guard.py").write_text(
            "def guard(tool_name='', args=None, **kw):\n    return None\n",
            encoding="utf-8",
        )
        findings = lint_agent_dir(out)
        codes = {f.code for f in findings if f.level == WARN}
        self.assertNotIn("agent-guard-shape", codes)

    def test_verify_fails_on_missing_manifest(self) -> None:
        out = scaffold_agent("demo-bank", None, self.tmp, modules=["tools"])
        (out / "plugin.yaml").unlink()
        results = verify_agent_dir(out, timeout=60)
        self.assertFalse(results[0].ok)


if __name__ == "__main__":
    unittest.main()