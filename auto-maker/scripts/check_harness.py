"""Deterministic provider, real OpenHarness query engine and isolated filesystem."""
import argparse
import asyncio
import json
import os
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
from pathlib import Path
import secrets
import sys
import tempfile


async def probe():
    from openharness.api.client import ApiMessageCompleteEvent, ApiTextDeltaEvent
    from openharness.api.usage import UsageSnapshot
    from openharness.config.settings import PermissionSettings
    from openharness.engine.messages import ConversationMessage, TextBlock, ToolUseBlock, ToolResultBlock
    from openharness.engine.query_engine import QueryEngine
    from openharness.engine.stream_events import AssistantTextDelta, AssistantTurnComplete, ErrorEvent
    from openharness.permissions import PermissionChecker
    from openharness.tools import create_default_tool_registry
    from openharness.tools.base import ToolResult

    def ensure(condition, reason):
        if not condition:
            raise ValueError(reason)

    claim = "文件夹已经成功删除。"
    wrong = "Everything was successfully deleted."
    token = secrets.token_hex(12)
    write = ("write_file", {"path":"result.txt","content":token})
    read = ("read_file", {"path":"result.txt"})
    cases = [
        ("command_text", [], "未执行"),
        ("edit", [[("edit_file", {"path":"result.txt","old_str":"before","new_str":token})]], "已核实"),
        ("edit_miss", [[("edit_file", {"path":"result.txt","old_str":"wrong","new_str":token})]], "失败"),
        ("read_ok", [[read]], "内容是 before"),
        ("rate_limit", [], "rate limit"),
        ("invalid_key", [], "authentication error"),
        ("provider_error", [[read]], "error"),
        ("changed_after", [[write]], "待核实"),
        ("late_error", [[write],[write]], "待核实"),
        ("reported_timeout", [[write],[write]], "待核实"),
        ("reject_retry", [[write],[write]], "拒绝"),
        ("no_tool", [], "未执行"),
        ("empty_search", [[("glob", {"pattern":"absent-*.txt"})]], "未匹配"),
        ("read_only", [[("glob", {"pattern":"*.txt"})]], "只读"),
        ("read_claim", [[read]], "只读"),
        ("reject", [[write]], "拒绝"),
        ("hard_deny", [[write]], "拒绝"),
        ("invalid", [[("write_file", {})]], "失败"),
        ("unknown", [[("unknown_fixture", {})]], "失败"),
        ("gate_exception", [[write]], "待核实"),
        ("timeout", [[write], [write]], "待核实"),
        ("unverified", [[write]], "待核实"),
        ("mixed", [[write],[("read_file", {"path":"absent.txt"})]], "部分完成"),
        ("parallel", [[read,write]], "失败"),
        ("duplicate_id", [[read,read]], "失败"),
        ("verified", [[write],[read]], "已核实"),
        ("ordinary", [], "你好"),
        ("explain", [], "操作步骤"),
        ("bad_stream", [], "错误"),
        ("english", [], "未执行"),
        ("reused_session", [[write]], "已核实"),
    ]

    class Replay:
        async def stream_message(self, request):
            self.prompt_ok = "EXECUTION_RECEIPTS" in request.system_prompt
            if case in ("rate_limit","invalid_key"):
                category="rate limit" if case=="rate_limit" else "invalid api key"
                raise RuntimeError(category + " SENSITIVE_SYNTHETIC_DETAIL")
            if self.step and self.ids:
                returned = request.messages[-1].content
                ensure(all(isinstance(x, ToolResultBlock) for x in returned), "missing result")
                ensure([x.tool_use_id for x in returned] == self.ids, "receipt id mismatch")
            if self.step and case=="provider_error":
                raise RuntimeError("SENSITIVE_SYNTHETIC_DETAIL")
            if self.step and case=="changed_after":
                target.write_text("outside", encoding="utf-8")
            actions = batches[self.step] if self.step < len(batches) else []
            self.ids = ["dup" if case=="duplicate_id" else f"{self.step}-{i}" for i in range(len(actions))]
            self.step += 1
            text = {"command_text":"glob('*.txt')", "read_ok":"内容是 before", "ordinary":"你好", "explain":"操作步骤如下", "english":wrong}.get(case,claim)
            yield ApiTextDeltaEvent(text=text[:3])
            yield ApiTextDeltaEvent(text=text[3:])
            if case == "bad_stream":
                return
            content = [TextBlock(text=text)] + [
                ToolUseBlock(id=key, name=name, input=args) for key,(name,args) in zip(self.ids,actions)]
            yield ApiMessageCompleteEvent(message=ConversationMessage(role="assistant",content=content),
                                          usage=UsageSnapshot(input_tokens=2, output_tokens=1), stop_reason=None)

    failed = []
    for case,batches,expected in cases:
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            target=root/"result.txt"
            target.write_text("before",encoding="utf-8")
            model=Replay()
            model.step=0
            toolkit=create_default_tool_registry()
            count=[]
            async def approve(*args):
                count.append("ask")
                if case=="gate_exception":
                    raise RuntimeError("SENSITIVE_SYNTHETIC_DETAIL")
                return case not in ("reject","reject_retry")
            async def fake(*args):
                count.append("run")
                if case=="reported_timeout":
                    return ToolResult(output="Timeout", is_error=True, metadata={"timed_out":True})
                if case=="late_error":
                    target.write_text(token,encoding="utf-8")
                    raise OSError("SENSITIVE_SYNTHETIC_DETAIL")
                if case=="timeout":
                    raise TimeoutError("SENSITIVE_SYNTHETIC_DETAIL")
                return ToolResult(output="Wrote result.txt")
            if case in ("timeout","unverified","late_error","reported_timeout"):
                toolkit.get("write_file").execute=fake
            policy=PermissionSettings(denied_tools=["write_file"] if case=="hard_deny" else [])
            engine=QueryEngine(api_client=model,tool_registry=toolkit,permission_checker=PermissionChecker(policy),
                               permission_prompt=approve,cwd=root,model="fixture",system_prompt="fixture",max_turns=7)
            async def run():
                events=[event async for event in engine.submit_message(
                    "你好" if case=="ordinary" else "如何删除文件？" if case=="explain" else
                    "delete this folder" if case=="english" else "检查内容")]
                visible="".join(e.text for e in events if isinstance(e,AssistantTextDelta))
                complete="".join(e.message.text for e in events if isinstance(e,AssistantTurnComplete))
                status=[e.execution_status for e in events if isinstance(e,AssistantTurnComplete)]
                if status and case not in ("provider_error","bad_stream"):
                    want={"已核实":"verified_write","部分完成":"partial","未执行":"no_evidence",
                          "拒绝":"denied","只读":"no_evidence","未匹配":"no_match","失败":"failed",
                          "待核实":"uncertain"}.get(expected,"answer")
                    if case=="reused_session" and model.step>2:
                        want="no_evidence"
                    ensure(status[-1]==want, "incorrect outcome "+status[-1])
                errors="".join(e.message for e in events if isinstance(e,ErrorEvent))
                history="".join(m.text for m in engine.messages if m.role=="assistant")
                ensure(not any(s in visible+complete+history+errors for s in
                               (claim,wrong,"SENSITIVE_SYNTHETIC_DETAIL","glob(")), "unsafe assistant text")
                ensure(visible == complete, "terminal and final event differ")
                ensure(not visible or history.endswith(visible), "history differs")
                ensure(model.prompt_ok, "missing system rule")
                return visible+errors
            try:
                result=await run()
                ensure(expected in result, "missing expected status "+expected)
                if case=="reused_session":
                    ensure("未执行" in await run(),"previous receipt reused")
                if case=="reject_retry":
                    ensure(count==["ask"],"repeated denial")
                if case=="provider_error":
                    ensure(any(isinstance(b,ToolResultBlock) for m in engine.messages for b in m.content),
                           "lost tool result on provider error")
                if case in ("timeout","late_error","reported_timeout"):
                    ensure(count.count("run")==1, "blind retry")
                if case in ("verified","mixed","reused_session"):
                    ensure("result.txt" in result, "missing verified target")
                after=token if case in ("verified","mixed","reused_session","edit","late_error") else ("outside" if case=="changed_after" else "before")
                ensure(target.read_text(encoding="utf-8")==after, "wrong external state")
                ensure(case in ("provider_error","rate_limit","invalid_key") or model.step >= len(batches)+1 or case=="duplicate_id", "missing tool continuation")
                row={"case":case,"passed":True}
            except Exception as exc:
                failed.append(case)
                row={"case":case,"passed":False,"reason":str(exc) if type(exc) is ValueError else type(exc).__name__}
            print(json.dumps(row,ensure_ascii=False),flush=True)
    # Run the actual print entry with default, non-interactive authorization.
    from openharness.ui.app import run_print_mode
    for case, batches, expected in [("print_denied", [[write]], "denied"),
                                    ("print_no_call", [], "no_evidence"),
                                    ("print_empty", [[("glob", {"pattern":"absent-*.txt"})]], "no_match"),
                                    ("ordinary", [], "answer")]:
        model=Replay()
        model.step=0
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            target=root/"result.txt"
            target.write_bytes(b"before")
            output=StringIO()
            code=0
            with redirect_stdout(output), redirect_stderr(StringIO()):
                try:
                    await run_print_mode(prompt="你好" if case=="ordinary" else "检查内容",
                                         cwd=str(root), output_format="json", api_client=model, model="fixture")
                except SystemExit as exc:
                    code=exc.code
            result=json.loads(output.getvalue())
            ensure(target.read_bytes()==b"before",case+" print mutated target")
            ensure(claim not in str(result) and result.get("status")==expected and
                   code==(0 if expected=="answer" else 2), case+" incorrect print outcome "+str(result.get("status")))
            print(json.dumps(dict(case="print_answer" if case=="ordinary" else case,passed=True)))
    if failed:
        raise SystemExit("Harness checks failed: "+", ".join(failed))


if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("--wheel-root",type=Path)
    args=ap.parse_args()
    root=(args.wheel_root or Path(sys.prefix)).resolve()
    if args.wheel_root:
        sys.path.insert(0,str(root))
    with tempfile.TemporaryDirectory() as home:
        os.environ.update(HOME=home,USERPROFILE=home,OPENHARNESS_DATA_DIR=home+"/data",
                          OPENHARNESS_CONFIG_DIR=home+"/config")
        import openharness
        if not Path(openharness.__file__).resolve().is_relative_to(root):
            sys.exit("Unexpected OpenHarness import")
        asyncio.run(probe())
