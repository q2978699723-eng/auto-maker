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


def fallback():
    from openharness.tools.file_write_tool import FileWriteTool, FileWriteToolInput
    from openharness.tools.base import ToolExecutionContext
    parent = Path.cwd() / "blocked"
    parent.write_bytes(b"original")
    try:
        asyncio.run(FileWriteTool().execute(
            FileWriteToolInput(path="blocked/file.txt", content="forbidden"),
            ToolExecutionContext(cwd=parent.parent)))
    except OSError:
        return (True, b"original"), (parent.is_file(), parent.read_bytes())
    raise AssertionError("Invalid parent accepted")
