import unittest
from unittest.mock import patch
import core


class Stock(unittest.TestCase):
    def setUp(self):
        self.opened = core.run({"op": "open"})
        self.sid = self.opened["session"]

    def call(self, name="compare", sid=None, **args):
        return core.run(dict(op="call", session=sid or self.sid, name=name, args=args))

    def compare(self, **kwargs):
        return self.call(**dict(dict(warehouse="A", expected=20, actual=18), **kwargs))

    def test_tools(self):
        self.assertEqual(set(self.opened["tools"]), {"compare", "summary", "matched"})
        for x in ("refund", "notify", "delegate", "schedule", "shell", "write"):
            self.assertEqual(self.call(x), {"error": "DENIED"})

    def test_flow(self):
        self.assertEqual(self.compare(), {"result": {"仓位": "A", "差额": -2, "结论": "少收"}})
        self.assertEqual(self.compare(actual=99999)["result"]["结论"], "多收")
        self.assertEqual(self.compare(actual=0, expected=0)["result"]["结论"], "相符")
        self.assertEqual(self.call("summary")["result"], {"核对笔数": 3, "差异笔数": 2})

    def test_input(self):
        self.assertEqual(self.call(warehouse="A"), {"error": "INVALID_FIELDS"})
        for v in (-1, 100000, False, "3", 1.2):
            self.assertIn("error", self.compare(actual=v))
        self.assertEqual(self.call("summary")["result"]["核对笔数"], 0)

    def test_access(self):
        self.assertEqual(self.compare(warehouse="B"), {"error": "DENIED"})
        self.assertEqual(self.compare(role="admin"), {"error": "INVALID_FIELDS"})
        self.assertEqual(core.run(dict(op="open", subject="admin")), {"error": "INVALID_REQUEST"})
        with patch.object(core.actions, "role_for", return_value="auditor"):
            self.assertEqual(self.compare(), {"error": "DENIED"})
            self.assertEqual(core.run({"op": "open"}), {"error": "DENIED"})
        with patch.object(core, "identity", return_value="another-user"):
            self.assertEqual(self.call("summary"), {"error": "INVALID_SESSION"})

    def test_guard(self):
        for result in (False, None, "yes", 1):
            with patch.object(core.actions, "authorize", return_value=result):
                self.assertEqual(self.compare(), {"error": "DENIED"})
        with patch.object(core.actions, "authorize", side_effect=TimeoutError):
            self.assertEqual(self.compare(), {"error": "DENIED"})
        with patch.object(core, "identity", side_effect=OSError):
            self.assertEqual(self.compare(), {"error": "UNAVAILABLE"})
        self.assertEqual(self.call("summary")["result"]["核对笔数"], 0)

    def test_sessions(self):
        self.compare()
        sid = core.run(dict(op="open"))["session"]
        self.assertNotEqual(sid, self.sid)
        self.assertEqual(self.call("summary", sid=sid)["result"]["核对笔数"], 0)
        self.assertEqual(self.call("summary")["result"]["核对笔数"], 1)
        self.assertEqual(core.run(dict(op="close", session=self.sid)), {"closed": True})
        self.assertEqual(self.call("summary"), {"error": "INVALID_SESSION"})

    def test_expired(self):
        with patch.object(core.time, "time", return_value=core.time.time()+901):
            self.assertEqual(self.compare(), {"error": "INVALID_SESSION"})

    def test_limit(self):
        for _ in range(15):
            self.assertIn("result", self.call("summary"))
        self.assertEqual(self.compare(), {"error": "LIMIT"})
        second = core.run({"op":"open"})["session"]
        self.assertEqual(self.call("matched", sid=second, warehouse="B"), {"error":"DENIED"})
        for _ in range(13):
            self.assertIn("result", self.compare(sid=second, actual=20))
        self.assertEqual(self.call("matched", sid=second, warehouse="A"), {"result":{"相符笔数":13}})
        self.assertEqual(self.call("summary", sid=second), {"error":"LIMIT"})

    def test_matched(self):
        self.assertEqual(self.call("matched", warehouse="A"), {"result":{"相符笔数":0}})
        self.compare()
        self.compare(actual=20)
        for _ in range(2):
            self.assertEqual(self.call("matched", warehouse="A"), {"result":{"相符笔数":1}})
        self.compare(actual=0, expected=0)
        self.assertEqual(self.compare(actual=-1, expected=-1), {"error":"INVALID_INPUT"})
        self.assertEqual(self.call("summary"), {"result":{"核对笔数":3, "差异笔数":1}})
        self.assertEqual(self.call("matched", warehouse="A"), {"result":{"相符笔数":2}})
        sid = core.run({"op":"open"})["session"]
        self.assertEqual(self.call("matched", sid=sid, warehouse="A"), {"result":{"相符笔数":0}})
        self.assertEqual(core.run(dict(op="close", session=self.sid)), {"closed":True})
        self.assertEqual(self.call("matched", warehouse="A"), {"error":"INVALID_SESSION"})

    def test_matched_access(self):
        self.compare(actual=20)
        self.assertEqual(self.compare(warehouse="B", actual=20), {"error":"DENIED"})
        self.assertEqual(self.call("matched", warehouse="B"), {"error":"DENIED"})
        self.assertEqual(self.call("matched"), {"error":"INVALID_FIELDS"})
        self.assertEqual(self.call("matched", warehouse="A", role="clerk"), {"error":"INVALID_FIELDS"})
        with patch.object(core.actions, "role_for", return_value="auditor"):
            self.assertEqual(self.call("matched", warehouse="A"), {"error":"DENIED"})
        with patch.object(core, "identity", return_value="another-user"):
            self.assertEqual(self.call("matched", warehouse="A"), {"error":"INVALID_SESSION"})
        self.assertEqual(self.call("matched", warehouse="A"), {"result":{"相符笔数":1}})
        self.assertEqual(self.call("summary"), {"result":{"核对笔数":1,"差异笔数":0}})

    def test_failure(self):
        def broken(args, state):
            state["count"] = 100
            raise RuntimeError("do not disclose")
        with patch.object(core.actions, "compare", broken):
            self.assertEqual(self.compare(), {"error": "TOOL_FAILED"})
        with patch.object(core.actions, "compare", return_value={"result": "工" * 513}):
            self.assertEqual(self.compare(), {"error": "OUTPUT_LIMIT"})
        self.assertEqual(self.call("summary")["result"]["核对笔数"], 0)
