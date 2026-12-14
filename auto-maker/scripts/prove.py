"""Run reviewed tests in a fresh interpreter. Collect observed calls per passing test."""
import json
import sys
import unittest
from pathlib import Path

root = Path.cwd().resolve()
sys.path.insert(0, str(root))
import checks

hits = {}


class Evidence(unittest.TextTestResult):
    def startTest(self, test):
        super().startTest(test)
        self.calls = set()
        self.method = getattr(test, test._testMethodName).__code__
        self.active = False
        sys.setprofile(self.observe)

    def observe(self, frame, event, arg):
        if frame.f_code is self.method:
            if event in ("call", "return"):
                self.active = event == "call"
        elif self.active and event == "call":
            file = frame.f_code.co_filename
            if file in sources:
                self.calls.add(sources[file] + "." + frame.f_code.co_name)

    def stopTest(self, test):
        sys.setprofile(None)
        super().stopTest(test)

    def addSuccess(self, test):
        hits[test.id().removeprefix("checks.")] = sorted(self.calls)
        super().addSuccess(test)


sources = {str(root / (k + ".py")): k for k in ("core", "actions")}
suite = unittest.defaultTestLoader.loadTestsFromModule(checks)
result = unittest.TextTestRunner(resultclass=Evidence, verbosity=2).run(suite)
if not result.wasSuccessful() or not result.testsRun or len(hits) != result.testsRun:
    raise SystemExit("存在失败、跳过、预期失败或重复的测试")
(root/"proof.json").write_text(json.dumps(hits, indent=2), encoding="utf-8")
