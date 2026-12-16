"""Per-request execution evidence. Never infer a mutation from model/tool prose."""
from __future__ import annotations

import asyncio
import hashlib
import os
from pathlib import Path
import re

from openharness.engine.messages import TextBlock, ToolResultBlock

RULES = """
[EXECUTION_RECEIPTS]
Use structured calls, never simulated commands or fabricated output. Wait for each
dependent result. Only report the exact action and target verified in this request.
A search, a read, an empty match, output text or a zero process exit cannot prove a
write, deletion or delivery. Never infer absence from an empty search. Report
denial, failure, partial completion and unverified effects separately. Do not retry
a denied or uncertain mutation. Ask for clarification on ambiguous targets.
普通问答正常回答。区分已核实、未执行、失败和待核实。没有回执禁止声称成功。
"""

# Language detection is only a backstop for prose. All tool failures, empty
# searches and verified mutations are rendered independently of the model.
CLAIM = re.compile(
    r"(?:已(?:经)?|成功|顺利|确认|完成了).{0,20}(?:删|清理|移除|清空|创建|写入|新增|保存|发送|执行|修改|更新|完成|提交|投递|取消|提醒|设置|转移|移动|操作|不存在|处理|解决|搞定)"
    r"|(?:删除|清理|移除|写入|保存|操作|执行|发送|修改|更新|任务|处理|提交|创建|文件).{0,14}(?:成功|完成|完毕|好了|掉了|不存在|没有了)"
    r"|(?:删|移除|写入|发送|处理|搞定|办妥|创建|改好|清空)(?:好了|完了|掉了|了)[。！!\s]*$"
    r"|(?:搞定|办妥|处理好|大功告成|已办|已清除|已经没有|已找不到|不复存在|都好啦|全部完成|完成了|已经不在|已被移走|\btask finished\b)"
    r"|\b(?:done|deleted|removed|wrote|written|saved|sent|executed|created|updated|successfully|completed|succeeded|no longer exists)\b",
    re.I | re.S)
ACTION = re.compile(r"删除|删掉|清空|移除|清理|代发|发送|保存到|写入|创建|新建|帮我执行|替我执行|处理文件|修改|改名|移动|转移|重命名|帮我把|移到|清掉|删了|发给|部署|提交|取消|提醒我|"
                    r"\b(?:delete|remove|rename|move|edit|update|run command|write|save|send|execute|create|erase)\b", re.I)
QUESTION = re.compile(r"^(?:请问|如何|怎么|为什么|解释|示例|how |what |why |explain )", re.I)
EMPTY = {"(no matches)", "(no results)", "no matches", "no matches found", ""}
FILES = {"write_file", "edit_file"}


def provider_error(exc):
    """Expose a stable error class, never provider bodies, paths or credentials."""
    detail = str(exc).casefold()
    code = getattr(exc, "status_code", None)
    if code == 429 or "rate limit" in detail or "rate_limit" in detail:
        return "rate limit 请求受限，请稍后再试"
    if code in (401, 403) or any(x in detail for x in ("unauthorized", "invalid api key", "authentication")):
        return "authentication error 请检查模型凭据和权限"
    if isinstance(exc, TimeoutError) or "timed out" in detail or "timeout" in detail:
        return "timeout 请求超时，重试前请核对操作状态"
    if isinstance(exc, ConnectionError) or "connection" in detail:
        return "network connection error 请检查网络"
    return "provider error 模型响应异常，操作结果待核实"


def confirm_bytes(path: Path, text: str) -> dict:
    expected = text.replace("\n", os.linesep).encode("utf-8")
    if not path.is_file() or path.stat().st_size != len(expected) or path.read_bytes() != expected:
        raise OSError("file readback mismatch")
    return {"verified_path":str(path), "verified_sha256":hashlib.sha256(expected).hexdigest()}


class Receipts:
    def __init__(self, messages):
        self.request = next((m.text for m in reversed(messages)
                             if m.role == "user" and m.text and not m.text.startswith("# Coordinator")), "")
        self.ids = set()
        self.attempts = 0
        self.status = "pending"
        self.states = []
        self.verified = {}
        self.hold = False
        self.batch = False
        self.read_only = True
        self.denied = set()
        self.proofs = {}
        self.timeouts = set()
        self.unverified = []

    def start(self, calls):
        ids = [c.id for c in calls]
        if any(not key.strip() or key in self.ids for key in ids) or len(set(ids)) != len(ids):
            return False
        self.ids.update(ids)
        self.batch = len(ids)>1
        return True

    async def execute(self, invoke, context, name, key, args):
        self.attempts += 1
        def failed(label, detail):
            self.states.append(label)
            self.hold |= label in ("拒绝", "待核实")
            return ToolResultBlock(tool_use_id=key, content=detail, is_error=True)

        try:
            tool = context.tool_registry.get(name)
            mutable = False
            if tool:
                try:
                    mutable = not tool.is_read_only(tool.input_model.model_validate(args))
                except Exception:
                    return failed("失败", "Invalid tool input")
            if mutable:
                self.read_only = False
                if self.hold:
                    return failed("已停止", "Mutation blocked until prior result is reconciled")
                if self.batch:
                    return failed("失败", "Submit one mutation at a time after reading prior results")
            result = await invoke(context, name, key, args, receipts=self)
            if result.tool_use_id != key:
                return failed("待核实", "Receipt ID mismatch")
            if key in self.timeouts:
                return failed("待核实", "Tool timed out. Check state before retry.")
            if result.is_error:
                return failed("拒绝" if key in self.denied else "失败", result.content)
            if name in FILES:
                proof = self.proofs.pop(key, None)
                if not proof:
                    return failed("待核实", "No independent write verification")
                self.verified[proof[0]] = proof[1]
            elif mutable:
                self.unverified.append(name)
            elif name in {"glob","grep"} and result.content.strip().lower() in EMPTY:
                self.states.append("未匹配")
            return result
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            return failed("待核实", f"{name}: {type(exc).__name__}. Check state before retrying.")

    def render(self, message):
        if message.tool_uses:
            # Never leak speculative text from an intermediate model turn.
            return message.model_copy(update={"content":message.tool_uses})
        self.status, text = self.summary(message.text)
        if text == message.text:
            return message
        return message.model_copy(update={"content":[TextBlock(text=text)]})

    def summary(self, text):
        confirmed = []
        states = list(self.states)
        for path, digest in self.verified.items():
            try:
                if (path.resolve(strict=True) != path or not path.is_file()
                        or hashlib.sha256(path.read_bytes()).hexdigest() != digest):
                    states.append("待核实")
                else:
                    confirmed.append(re.sub(r"[\x00-\x1f\x7f]", "?", str(path)))
            except (OSError, RuntimeError):
                states.append("待核实")
        if self.unverified and confirmed:
            states.append("待核实")
        if confirmed:
            result = "已核实写入并回读 " + "、".join(confirmed)
            if states:
                result = "部分完成。" + result + "。其余操作" + "、".join(dict.fromkeys(states))
            return ("partial" if states else "verified_write"), result + "。仅核实上述文件内容。"
        action = ACTION.search(self.request) and not QUESTION.search(self.request.strip())
        claim = CLAIM.search(text)
        if "待核实" in states:
            # A description of a read-only tool failure cannot certify a mutation.
            if self.read_only and not (action or claim) and re.search(r"\b(failure|error|failed)\b|遇到异常", text, re.I):
                return "uncertain", text
            return "uncertain", "结果待核实。工具或授权检查异常。请先检查目标状态，已停止后续写入。"
        if "拒绝" in states:
            return "denied", "拒绝执行。未获授权，已停止后续写入。"
        if "失败" in states:
            return "failed", "工具执行失败。请检查工具回执及目标状态。"
        if "未匹配" in states:
            return "no_match", "查询未匹配。请核对目录和搜索范围，不能据此判断目标不存在。"
        if not self.read_only:
            return "uncertain", "工具已返回。业务结果待核实，请核对目标对象。"
        simulated = re.search(r"(?i)\b(?:glob|read_file|write_file|edit_file|bash|grep)\s*\(|<tool_call>|\brm\s+-", text)
        if action or claim or (simulated and not QUESTION.search(self.request.strip())):
            return "no_evidence", ("只读查询没有产生写入或删除回执。" if self.attempts else
                    "未执行。当前请求没有工具回执，请核对目标和操作。")
        return "answer", text
