"""Model fixture only. Exercise a freshly installed wheel's real OpenHarness tools."""
import asyncio
from pathlib import Path
import sys
import tempfile

from openharness.api.client import ApiMessageCompleteEvent
from openharness.api.usage import UsageSnapshot
from openharness.config.settings import PermissionSettings
from openharness.engine.messages import ConversationMessage, TextBlock, ToolUseBlock, ToolResultBlock
from openharness.engine.query_engine import QueryEngine
from openharness.engine.stream_events import ToolExecutionCompleted
from openharness.permissions import PermissionChecker
from openharness.tools import create_default_tool_registry
import openharness

assert Path(openharness.__file__).resolve().is_relative_to(Path(sys.prefix).resolve())
from openharness.tools.file_write_tool import DESCRIPTION_TEST
assert DESCRIPTION_TEST=="write-read-check"


class Model:
    def __init__(self,actions):
        self.actions=iter(actions)
        self.count=0

    async def stream_message(self,request):
        if self.count:
            result=request.messages[-1].content[-1]
            assert isinstance(result,ToolResultBlock) and result.tool_use_id==f"t{self.count}"
        self.count+=1
        item=next(self.actions,None)
        block=(ToolUseBlock(id=f"t{self.count}",name=item[0],input=item[1]) if item
               else TextBlock(text="done"))
        yield ApiMessageCompleteEvent(message=ConversationMessage(role="assistant",content=[block]),
                                      usage=UsageSnapshot(input_tokens=2,output_tokens=1),stop_reason=None)


async def run(root,actions,deny=False):
    model=Model(actions)
    rules=PermissionSettings(allowed_tools=["bash","read_file","write_file"],denied_tools=["write_file"] if deny else [])
    engine=QueryEngine(api_client=model,tool_registry=create_default_tool_registry(),
                       permission_checker=PermissionChecker(rules),cwd=root,
                       model="test",system_prompt="test",max_turns=9)
    events=[e async for e in engine.submit_message("fix total in this fixture") if isinstance(e,ToolExecutionCompleted)]
    assert len(events)==len(actions) and model.count==len(actions)+1
    return events


async def check(root):
    file=root/"total.py"
    test=("bash",{"command":"python -B total.py"})
    # A real nonzero process exit must reach the next model request.
    file.write_text("assert 2-3==5\n")
    edit=("write_file",{"path":"total.py","content":"assert 2+3==5\nprint('TOTAL_OK')\n"})
    read=("read_file",{"path":"total.py"})
    assert (await run(root,[edit],True))[0].is_error and "2-3" in file.read_text()
    assert not await run(root,[]) and "2-3" in file.read_text()
    events=await run(root,[test,read,edit,read,test])
    assert [e.is_error for e in events]==[True,False,False,False,False],events
    assert "AssertionError" in events[0].output and "2-3" in events[1].output
    assert "2+3" in events[3].output and "TOTAL_OK" in events[4].output
    assert "2+3" in file.read_text()
    print("PASS wheel import, deny, empty tool evidence, fail/read/write/read/rerun")


with tempfile.TemporaryDirectory() as tmp:
    asyncio.run(check(Path(tmp)))
