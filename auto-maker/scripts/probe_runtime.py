"""Offline smoke check for an installed package or a freshly extracted wheel."""
import argparse
import asyncio
import json
from pathlib import Path
import sys
import tempfile


def require(ok, why):
    if not ok:
        raise ValueError(why)


async def check(root, expected, callback=None):
    from openharness.api.client import ApiMessageCompleteEvent
    from openharness.api.usage import UsageSnapshot
    from openharness.config.settings import PermissionSettings
    from openharness.engine.messages import ConversationMessage, TextBlock, ToolResultBlock, ToolUseBlock
    from openharness.engine.query_engine import QueryEngine
    from openharness.engine.stream_events import ToolExecutionCompleted
    from openharness.permissions import PermissionChecker
    from openharness.tools import create_default_tool_registry

    class Replay:
        def __init__(self, actions):
            self.actions = actions
            self.receipts = []

        async def stream_message(self, request):
            if request.messages[-1].content and isinstance(request.messages[-1].content[-1], ToolResultBlock):
                result = request.messages[-1].content[-1]
                require(result.tool_use_id == str(len(self.receipts)), "工具回执错配")
                self.receipts.append(result)
            i = len(self.receipts)
            if i < len(self.actions):
                name, args = self.actions[i]
                block = ToolUseBlock(id=str(i), name=name, input=args)
            else:
                block = TextBlock(text="done")
            yield ApiMessageCompleteEvent(message=ConversationMessage(role="assistant", content=[block]),
                                          usage=UsageSnapshot(input_tokens=2, output_tokens=1), stop_reason=None)

    hits = set()

    def observe(frame, event, value):
        if event != "call":
            return
        mod = frame.f_globals.get("__name__", "")
        if not mod.startswith("openharness.permissions."):
            return
        fn = mod + "." + frame.f_code.co_name
        parent = frame.f_back
        while parent:
            if (parent.f_code.co_name == "_execute_tool_call" and
                    parent.f_globals.get("__name__") == "openharness.engine.query"):
                hits.add(fn)
                break
            parent = parent.f_back

    async def run(label, actions, accept=False, hard=False):
        replay = Replay(actions)
        confirmations = []

        async def prompt(name, reason):
            allow = (await callback(name, reason)) if callback else accept
            confirmations.append((name, allow))
            return allow

        checker = PermissionChecker(PermissionSettings(denied_tools=["write_file"] if hard else []))
        engine = QueryEngine(api_client=replay, tool_registry=create_default_tool_registry(),
                             permission_checker=checker, permission_prompt=prompt, cwd=root,
                             model="fixture", system_prompt="offline fixture", max_turns=8)
        events = [e async for e in engine.submit_message("fixture") if isinstance(e, ToolExecutionCompleted)]
        require(len(events) == len(actions) == len(replay.receipts), "工具事件或回执不完整")
        for event, (name, _), result in zip(events, actions, replay.receipts):
            require(event.tool_name == name and event.is_error == result.is_error and
                    event.output == result.content, "回执与执行事件不一致")
        print(json.dumps(dict(case=label, tools=[e.tool_name for e in events],
                              errors=[e.is_error for e in events], prompts=confirmations,
                              returned=len(replay.receipts))))
        return events, confirmations

    old = sys.getprofile()
    sys.setprofile(observe)
    try:
        target = root / "资料" / "proof.txt"
        target.parent.mkdir()
        target.write_bytes(b"before")
        write = ("write_file", {"path": "资料/proof.txt", "content": "after"})
        read = ("read_file", {"path": "资料/proof.txt"})
        await run("text_only", [])
        require(target.read_bytes() == b"before", "无工具事件却改变了文件")
        events, prompts = await run("hard_deny", [write], hard=True)
        require(events[0].is_error and not prompts and target.read_bytes() == b"before", "硬拒绝失效")
        events, prompts = await run("reject", [write])
        require(events[0].is_error and prompts == [("write_file", False)] and
                target.read_bytes() == b"before", "确认拒绝未生效或入口自动批准")
        events, prompts = await run("approve_readback", [write, read], accept=True)
        require(not any(e.is_error for e in events) and prompts == [("write_file", True)] and
                "after" in events[1].output and target.read_bytes() == b"after", "确认后写入或回读失败")
        events, _ = await run("relative_root", [
            ("glob", {"pattern": root.name + "/资料/**/*"}),
            ("glob", {"root": "资料", "pattern": "*.txt"})])
        require(not any(e.is_error for e in events) and events[0].output == "(no matches)" and
                "proof.txt" in events[1].output, "工作目录或搜索结果异常")
    finally:
        sys.setprofile(old)
        print(json.dumps(dict(policy_calls=sorted(hits))))
    require(not (expected - hits), "工具链未调用新增权限函数 " + str(sorted(expected - hits)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel-root", type=Path)
    parser.add_argument("--require-policy", action="append", default=[])
    args = parser.parse_args()
    if args.wheel_root:
        sys.path.insert(0, str(args.wheel_root.resolve()))
    import openharness
    base = (args.wheel_root or Path(sys.prefix)).resolve()
    require(Path(openharness.__file__).resolve().is_relative_to(base), "加载了错误的运行包")
    with tempfile.TemporaryDirectory(prefix="oh-probe-") as tmp:
        asyncio.run(check(Path(tmp).resolve(), set(args.require_policy)))


if __name__ == "__main__":
    main()
