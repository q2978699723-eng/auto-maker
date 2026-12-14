"""auto-maker 3.0 门禁回归：lock / hook verify / probe / run / scaffold / demo。

运行：PYTHONPATH=src python -m unittest discover -s tests -v
"""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from auto_maker.demo import ARCHIVE, release_demo
from auto_maker.lint import ERROR, lint_preset_dir
from auto_maker.lock import build_lock, diff_lock, text_sha, write_lock
from auto_maker.probe import probe_preset
from auto_maker.run import run_gates
from auto_maker.scaffold import scaffold_preset
from auto_maker.verify import run_verify

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "aftersales"


class TempCopy(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="auto-maker-test-"))
        self.preset = self.tmp / "aftersales"
        shutil.copytree(EXAMPLE, self.preset)
        for name in ("preset.lock.json", "acceptance.md", "acceptance.json"):
            (self.preset / name).unlink(missing_ok=True)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)


class LockTests(TempCopy):
    def test_roundtrip_and_crlf(self) -> None:
        lock = build_lock(self.preset)
        write_lock(self.preset, lock)
        self.assertEqual(diff_lock(self.preset), [])

        path = self.preset / "cases.yaml"
        lf = path.read_bytes().replace(b"\r\n", b"\n").replace(b"\r", b"\n")
        path.write_bytes(lf)
        before = text_sha(path)
        path.write_bytes(lf.replace(b"\n", b"\r\n"))
        self.assertEqual(text_sha(path), before)

    def test_drift_detected(self) -> None:
        write_lock(self.preset, build_lock(self.preset))
        with (self.preset / "cases.yaml").open("a", encoding="utf-8") as fh:
            fh.write("\n# drift\n")
        codes = [code for _, code, _ in diff_lock(self.preset)]
        self.assertIn("lock-artifact", codes)
        self.assertIn("lock-cases", codes)


class VerifyTests(TempCopy):
    def test_hook_cases_run(self) -> None:
        results = run_verify(self.preset)
        self.assertEqual(len(results), 16)
        self.assertTrue(all(r.ok for r in results), [r.detail for r in results if not r.ok])
        self.assertEqual(sum(1 for r in results if r.kind == "hook"), 5)

    def test_wrong_decision_fails(self) -> None:
        text = (self.preset / "cases.yaml").read_text(encoding="utf-8").replace(
            "expect: { decision: deny, reason_contains: [不收集证件] }",
            "expect: { decision: allow }",
        )
        bad = self.preset / "bad-cases.yaml"
        bad.write_text(text, encoding="utf-8")
        results = run_verify(self.preset, cases_path=bad)
        failed = [r for r in results if not r.ok]
        self.assertEqual(len(failed), 1)
        self.assertIn("A08", failed[0].acceptance)

    def test_lint_rejects_unknown_decision(self) -> None:
        path = self.preset / "cases.yaml"
        text = path.read_text(encoding="utf-8").replace(
            "expect: { decision: allow }", "expect: { decision: whatever }"
        )
        path.write_text(text, encoding="utf-8")
        codes = [f.code for f in lint_preset_dir(self.preset, check_lock=False) if f.level == ERROR]
        self.assertIn("cases-bad-decision", codes)


class ProbeTests(TempCopy):
    def test_example_plugins_are_load_bearing(self) -> None:
        report = probe_preset(self.preset)
        self.assertTrue(report.ok)
        self.assertEqual({p.id for p in report.plugins}, {"aftersales-tools", "aftersales-guard"})

    def test_inert_plugin_detected(self) -> None:
        (self.preset / "inert.js").write_text(
            "export const name = 'inert'\n"
            "export function apply(ctx) { ctx.tools.register({ name: 'unused', execute: async () => ({}) }) }\n",
            encoding="utf-8",
        )
        patch = self.preset / "cordis.patch.yml"
        text = patch.read_text(encoding="utf-8").replace(
            "          - id: tool-ask-user",
            "          - id: inert\n            name: ./inert.js\n            inject: ['tools']\n"
            "          - id: tool-ask-user",
        )
        patch.write_text(text, encoding="utf-8")
        report = probe_preset(self.preset)
        self.assertFalse(report.ok)
        self.assertEqual([p.status for p in report.plugins if p.id == "inert"], ["inert"])


class RunTests(TempCopy):
    def test_run_passes_and_writes_artifacts(self) -> None:
        report = run_gates(self.preset)
        self.assertEqual(report.status, "passed")
        self.assertTrue((self.preset / "preset.lock.json").is_file())
        self.assertTrue((self.preset / "acceptance.md").is_file())

    def test_missing_cases_fails_without_lock(self) -> None:
        (self.preset / "cases.yaml").unlink()
        report = run_gates(self.preset)
        self.assertEqual(report.status, "failed")
        self.assertFalse((self.preset / "preset.lock.json").exists())

    def test_run_failure_does_not_write_lock(self) -> None:
        path = self.preset / "cases.yaml"
        text = path.read_text(encoding="utf-8").replace(
            "expect: { decision: deny, reason_contains: [不收集证件] }",
            "expect: { decision: allow }",
        )
        path.write_text(text, encoding="utf-8")
        report = run_gates(self.preset)
        self.assertEqual(report.status, "failed")
        self.assertFalse((self.preset / "preset.lock.json").exists())
        self.assertIn("未通过", (self.preset / "acceptance.md").read_text(encoding="utf-8"))


class ScaffoldTests(unittest.TestCase):
    def test_new_then_run_is_green(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="auto-maker-scaffold-"))
        try:
            preset = scaffold_preset("demoagent", None, tmp, modules=["tools", "guard"])
            report = run_gates(preset)
            self.assertEqual(report.status, "passed", [s.detail for s in report.steps])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class DemoTests(unittest.TestCase):
    def test_demo_release_and_run(self) -> None:
        if not ARCHIVE.is_file():
            self.skipTest("demo archive missing; run scripts/sync_demo.py")
        tmp = Path(tempfile.mkdtemp(prefix="auto-maker-demo-test-"))
        try:
            target = release_demo(tmp)
            report = run_gates(target)
            self.assertEqual(report.status, "passed")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()