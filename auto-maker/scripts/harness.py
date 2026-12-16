"""Reviewed OpenHarness 0.1.9 changes. Apply only to a fresh approved tree."""
from functools import lru_cache
from pathlib import Path
from zipfile import ZipFile

ASSETS = Path(__file__).resolve().parents[1]/"assets"
PREFIX = "src/openharness/"
INPUTS = ("engine/stream_events.py", "engine/query.py", "engine/query_engine.py", "ui/app.py",
          "tools/file_write_tool.py", "tools/file_edit_tool.py")


def transform(files):
    out = {}
    for name in INPUTS:
        source = files[PREFIX+name].decode()
        def edit(old, new, count=1):
            nonlocal source
            if source.count(old) != count:
                raise ValueError(f"源码结构与预期不同，请人工合并 {name} {old[:55]}")
            source = source.replace(old, new)

        if name == "engine/query.py":
            anchor = "from openharness.engine.messages import ("
            edit(anchor, "from openharness.engine.receipts import Receipts, RULES, provider_error\n"+anchor)
            edit("            error_msg = str(exc)", "            error_msg = provider_error(exc)")
            edit("{event.message}", "{provider_error(event.message)}")
            edit("Check your internet connection and try again.", "Check the target state before retrying.")
            edit("    turn_count = 0", "    ledger = Receipts(messages)\n    turn_count = 0")
            edit("                    system_prompt=context.system_prompt,", '                    system_prompt=context.system_prompt + "\\n" + RULES,')
            edit("                    yield AssistantTextDelta(text=event.text), None\n", "")
            edit('raise RuntimeError("Model stream finished without a final message")',
                 'yield ErrorEvent(message="模型响应错误，缺少最终消息，操作结果待核实。"), None\n            return')
            edit("        messages.append(final_message)", '''        if final_message.tool_uses and not ledger.start(final_message.tool_uses):
            ledger.status = "failed"
            final_message = final_message.model_copy(update={
                "content": [TextBlock(text="工具调用失败，回执 ID 缺失或重复，未执行本批操作。")]})
        else:
            final_message = ledger.render(final_message)
            if ledger.denied and not final_message.tool_uses and "You are a **coordinator**." in context.system_prompt:
                final_message.content.append(TextBlock(text=" (coordinator mode is active)"))
        messages.append(final_message)
        if final_message.text:
            yield AssistantTextDelta(text=final_message.text), None''')
            edit("AssistantTurnComplete(message=final_message, usage=usage)",
                 "AssistantTurnComplete(message=final_message, usage=usage, execution_status=ledger.status)")
            edit("await _execute_tool_call(context, tc.name, tc.id, tc.input)",
                 "await ledger.execute(_execute_tool_call, context, tc.name, tc.id, tc.input)", 2)
            edit("    tool_input: dict[str, object],\n) -> ToolResultBlock:",
                 "    tool_input: dict[str, object],\n    *, receipts: Receipts | None = None,\n) -> ToolResultBlock:")
            for indent, anchor in ((12,"if not confirmed:"),(8,"if pre_hooks.blocked:")):
                edit(anchor, anchor+"\n"+" "*(indent+4)+"if receipts is not None:\n"+
                     " "*(indent+8)+"receipts.denied.add(tool_use_id)")
            anchor = '            log.debug("permission blocked for %s: %s", tool_name, decision.reason)'
            edit(anchor, "            if receipts is not None:\n                receipts.denied.add(tool_use_id)\n"+anchor)
            edit("    elapsed = time.monotonic() - t0", '''    if receipts is not None and (result.metadata or {}).get("timed_out"):
        receipts.timeouts.add(tool_use_id)
    if receipts is not None and not result.is_error and tool_name in {"write_file", "edit_file"}:
        from openharness.tools.file_write_tool import FileWriteTool
        from openharness.tools.file_edit_tool import FileEditTool
        proof = result.metadata or {}
        if (type(tool) in (FileWriteTool, FileEditTool) and _file_path
                and proof.get("verified_path") == _file_path and proof.get("verified_sha256")):
            receipts.proofs[tool_use_id] = (Path(_file_path), proof["verified_sha256"])
    elapsed = time.monotonic() - t0''')
            # Only fall back to raw fields if the validated tool has no path.
            a = source.index('    for key in ("file_path"',source.index("def _resolve_permission_file_path"))
            b = source.index('    for attr in ("file_path"',a)
            c = source.index("    return None",b)
            source = source[:a]+source[b:c]+source[a:b]+source[c:]
        elif name == "engine/query_engine.py":
            edit('''        async for event, usage in run_query(context, query_messages):
            if isinstance(event, AssistantTurnComplete):
                self._messages = list(query_messages)''', '''        self._messages = query_messages
        async for event, usage in run_query(context, query_messages):''')
            edit("import AssistantTurnComplete, StreamEvent", "import StreamEvent")
        elif name == "engine/stream_events.py":
            edit("    usage: UsageSnapshot", '    usage: UsageSnapshot\n    execution_status: str = "answer"')
        elif name == "ui/app.py":
            edit('    collected_text = ""', '    collected_text = ""\n    outcome = "idle"')
            edit('            nonlocal collected_text\n            if isinstance(event, AssistantTextDelta):',
                 '            nonlocal collected_text, outcome\n            if isinstance(event, AssistantTextDelta):')
            edit("            elif isinstance(event, AssistantTurnComplete):",
                 "            elif isinstance(event, AssistantTurnComplete):\n                outcome = event.execution_status")
            edit('            elif isinstance(event, ErrorEvent):',
                 '            elif isinstance(event, ErrorEvent):\n                outcome = "error"')
            edit('{"type": "assistant_complete",', '{"type": "assistant_complete", "status": outcome,')
            edit('{"type": "result",', '{"type": "result", "status": outcome,')
            edit("            print(json.dumps(result))",
                 '            print(json.dumps(result))\n        if outcome not in {"answer", "verified_write", "idle"}:\n            raise SystemExit(2)')
            edit("        return True\n", "        return False\n", 2)
            edit("        ask_user_prompt=_noop_ask,\n    )",
                 "        ask_user_prompt=_noop_ask,\n        permission_mode=permission_mode,\n    )")
        else:
            edit("from pathlib import Path","from pathlib import Path\nfrom openharness.engine.receipts import confirm_bytes")
            label, value = ("Wrote","arguments.content") if "write" in name else ("Updated","updated")
            old = 'return ToolResult(output=f"'+label+' {path}")'
            edit(old, old[:-1]+", metadata=confirm_bytes(path, "+value+"))")
        compile(source, name, "exec")
        out[PREFIX+name] = source.encode()
    out[PREFIX+"engine/receipts.py"] = (ASSETS/"receipts.py").read_bytes()
    return out


@lru_cache(maxsize=1)
def overlay():
    with ZipFile(ASSETS/"openharness-0.1.9.zip") as z:
        return transform({PREFIX+n:z.read(PREFIX+n) for n in INPUTS})


def business_changes(changes):
    return {k:v for k,v in changes.items() if v != overlay().get(k)}
