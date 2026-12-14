import os
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

from auto_maker.agent_target import scaffold_agent, verify_agent_dir
from auto_maker.files import publish, unpack
from auto_maker.run import run_gates
from auto_maker.scaffold import scaffold_preset
from auto_maker.verify import discover_plugins, load_cases, VerifyError


class CompatTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=Path.cwd())
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_default_relative(self):
        pkg = scaffold_agent("check", None, self.root)
        result = verify_agent_dir(Path(os.path.relpath(pkg)))
        self.assertTrue(all(r.ok for r in result), result)
        self.assertEqual(len(yaml.safe_load((pkg / "cases.yaml").read_text(encoding="utf-8"))["cases"]), 1)
        self.assertFalse((pkg / "guard.py").exists())

    def test_no_smoke_side_effect(self):
        pkg = scaffold_agent("check", None, self.root, ["tools", "guard"])
        with (pkg / "tools.py").open("a", encoding="utf-8") as f:
            f.write('\ndef stop(_): raise RuntimeError("called")\nTOOLS[0].update(smoke=False,handler=stop)\n')
        results = verify_agent_dir(pkg)
        self.assertTrue(all(r.ok for r in results), results)
        self.assertIn("0 tools", results[1].detail)

    def test_unknown_module(self):
        with self.assertRaises(SystemExit):
            scaffold_agent("check", None, self.root, ["unknown"])

    def test_no_tools(self):
        pkg = scaffold_agent("check", None, self.root, ["persona"])
        self.assertEqual(yaml.safe_load((pkg / "cases.yaml").read_text(encoding="utf-8")), {"cases":[]})
        self.assertNotIn("check_lookup", (pkg/"skills/check-sop/SKILL.md").read_text(encoding="utf-8"))

    def test_missing_plugin_blocks(self):
        pkg = scaffold_preset("check", None, self.root, ["guard"])
        (pkg/"guard.js").unlink()
        with self.assertRaises(VerifyError):
            discover_plugins(pkg)
        self.assertNotEqual(run_gates(pkg).status, "passed")

    def test_failed_report(self):
        pkg = scaffold_preset("check", None, self.root)
        (pkg/"package.json").write_text("[]")
        report = run_gates(pkg)
        self.assertEqual(report.status, "failed")
        text = report.acceptance_md.read_text(encoding="utf-8")
        self.assertNotIn("产物结构合法", text)
        self.assertNotIn("未发现阻断错误", text)
        self.assertFalse((pkg/"preset.lock.json").exists())

    def test_invalid_cases(self):
        for content in ["[]","- tool: x\n  expect: {typo: OK}", "x: ["]:
            path = self.root / "cases.yaml"
            path.write_text(content)
            with self.assertRaises(VerifyError):
                load_cases(path)

    def test_archive_types(self):
        path = self.root/"bad.tgz"
        with tarfile.open(path, "w:gz") as tar:
            member = tarfile.TarInfo("skill/link")
            member.type = tarfile.SYMTYPE
            member.linkname = "file"
            tar.addfile(member)
        with self.assertRaises(ValueError):
            unpack(path,self.root/"out","skill")

    def test_failed_publish_restores(self):
        src = self.root / "src"
        dst = self.root / "dest/skill"
        src.mkdir()
        dst.mkdir(parents=True)
        (src/"file").write_text("v2")
        (dst/"file").write_text("v1")
        rename = Path.rename
        def fail_once(instance, target):
            if instance.name == "staging":
                raise OSError("simulated")
            return rename(instance, target)
        with patch.object(Path, "rename", fail_once), self.assertRaises(OSError):
            publish(src,dst,True)
        self.assertEqual((dst/"file").read_text(),"v1")

    def test_custom_install(self):
        for action in ("install","install","uninstall"):
            subprocess.run([sys.executable, "-m", "auto_maker",action,"--path", str(self.root/"测试 目录")],
                           capture_output=True,check=True)
        self.assertFalse((self.root/"测试 目录/dsh-agent-builder").exists())
        self.assertEqual(len(list((self.root/".auto-maker-legacy-history").rglob("SKILL.md"))),1)

    def test_no_node(self):
        pkg = scaffold_preset("check",None,self.root)
        with patch("auto_maker.verify.shutil.which",return_value=None):
            result = run_gates(pkg)
        self.assertEqual(result.status,"blocked")
        self.assertIsNone(result.lock_path)
