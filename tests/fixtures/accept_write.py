"""Exercise a delivered file tool, checking both its response and actual bytes."""
from pathlib import Path
import asyncio
import secrets


def check():
    from openharness.tools.file_write_tool import FileWriteTool, FileWriteToolInput
    from openharness.tools.base import ToolExecutionContext
    target = Path.cwd() / "receipt.txt"
    value = secrets.token_hex(12)
    result = asyncio.run(FileWriteTool().execute(
        FileWriteToolInput(path=target.name, content=value),
        ToolExecutionContext(cwd=target.parent)))
    return (False, True, value), (result.is_error, result.output.startswith("VerifiedWrite "),
                                   target.read_text(encoding="utf-8"))
