"""Check a reused built-in tool on a real file and a missing path."""
import asyncio
from pathlib import Path
import secrets


def read(path):
    from openharness.tools.file_read_tool import FileReadTool, FileReadToolInput
    from openharness.tools.base import ToolExecutionContext
    return asyncio.run(FileReadTool().execute(FileReadToolInput(path=path.name),
                                             ToolExecutionContext(cwd=path.parent)))


def check():
    path = Path.cwd() / "sample.txt"
    token = secrets.token_hex(9)
    path.write_bytes(token.encode())
    result = read(path)
    return (False, True, token), (result.is_error, token in result.output, path.read_text())


def fallback():
    path = Path.cwd() / "absent.txt"
    return (True, False), (read(path).is_error, path.exists())
