"""Standalone offline acceptance checks, run from source with Python 3.14."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path.cwd()))
from agent.iteration_budget import IterationBudget
from agent.memory_caller_scope import refused_tool_message
from agent.retry_utils import jittered_backoff, parse_retry_after_seconds


class Policy(unittest.TestCase):
    def test_stricter_limit(self):
        b = IterationBudget(2)
        self.assertEqual([b.consume(), b.consume(), b.consume()], [True, True, False])
        self.assertFalse(IterationBudget(0).consume())

    def test_budget(self):
        b = IterationBudget(500)
        with ThreadPoolExecutor(max_workers=8) as pool:
            self.assertEqual(sum(pool.map(lambda _: b.consume(), range(60))), 12)
        self.assertFalse(b.consume())
        b.refund()
        self.assertTrue(b.consume())
        self.assertFalse(b.consume())

    def test_memory_notice(self):
        for label in ("team_a", "/sensitive/name", "line\nbreak"):
            self.assertEqual(refused_tool_message(label), "记忆访问未获授权，请联系管理员。")

    def test_backoff(self):
        self.assertEqual(jittered_backoff(1, base_delay=2, max_delay=7, jitter_ratio=0), 2)
        self.assertEqual(jittered_backoff(2, base_delay=2, max_delay=7, jitter_ratio=0), 4)
        for _ in range(40):
            self.assertEqual(jittered_backoff(9, base_delay=2, max_delay=7), 7)
        self.assertEqual(parse_retry_after_seconds({"Retry-After": "30"}), 30)


if __name__ == "__main__":
    unittest.main(verbosity=2)
