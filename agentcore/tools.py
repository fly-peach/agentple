"""Function tools that act inside the task container through a taskbridge Session.

These mirror the codex tool surface mapped onto the PLE protocol: bash (exec),
read_file, write_file, edit_file (exact replacement, apply_patch semantics),
view_image (multimodal drawing/screenshot reading), plus a small plan tool and a
progress-summary tool. read_file transparently returns an image as an image, so
a raster drawing is never silently reduced to "binary file" text.
"""

from __future__ import annotations

from typing import Any

import taskbridge
from pydantic_ai import BinaryContent, ToolReturn
from pydantic_ai.tools import Tool

from . import config
from .imaging import _magic_media, prepare_image


def _clip(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    half = limit // 2
    return f"{text[:half]}\n[... {len(text) - limit} chars cut ...]\n{text[-half:]}"


class ToolKit:
    """Tools bound to one task Session."""

    def __init__(self, session: taskbridge.Session, cfg: Any):
        self.session = session
        self.cfg = cfg
        self.plan: list[str] = []

    def _remaining(self) -> float | None:
        left = self.session.time_left()
        if left is not None and self.cfg.MAX_TASK_SEC is not None:
            left = min(left, self.cfg.MAX_TASK_SEC)
        return left

    def _clamp(self, timeout_sec: int) -> int:
        left = self._remaining()
        cap = 600
        if left is not None:
            cap = min(cap, max(1, int(left - 5)))
        return max(1, min(int(timeout_sec or 120), cap))

    def _note(self, text: str) -> str:
        left = self._remaining()
        if left is None:
            return text
        return f"{text}\n[{int(left // 60)} min left]"

    def _image_return(self, path: str, data: bytes) -> ToolReturn | str:
        try:
            payload, media_type, note = prepare_image(data)
        except ValueError as exc:
            return f"error: {path}: {exc}"
        summary = f"{path}: image, {len(payload)} bytes {media_type}"
        if note:
            summary += f" ({note})"
        return ToolReturn(
            return_value=summary,
            content=[BinaryContent(data=payload, media_type=media_type)],
        )

    async def bash(self, command: str, timeout_sec: int = 120) -> str:
        """Run a bash command inside the task container and return its exit code and output."""
        timeout = self._clamp(timeout_sec)
        try:
            result = await self.session.exec(command, timeout)
        except taskbridge.Cancelled:
            raise
        except taskbridge.TaskError as exc:
            return f"error: {exc}"
        head = f"exit_code={result.get('exit_code')}"
        if result.get("timed_out"):
            head += " TIMED_OUT"
        output = result.get("output") or ""
        return self._note(_clip(head + "\n" + output, self.cfg.TOOL_OUTPUT_CHARS))

    async def read_file(self, path: str) -> ToolReturn | str:
        """Read a file from the task container. A raster image is returned as a picture you can see."""
        try:
            data = await self.session.read_file(path)
        except taskbridge.Cancelled:
            raise
        except taskbridge.TaskError as exc:
            return f"error: {exc}"
        if _magic_media(data):
            return self._image_return(path, data)
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            return (
                f"{path} is binary ({len(data)} bytes) and not a recognised image; inspect it with"
                " bash (pdfplumber, openpyxl, ifcopenshell) or convert it to PNG and call view_image."
            )
        return _clip(text, self.cfg.TOOL_OUTPUT_CHARS)

    async def view_image(self, path: str) -> ToolReturn | str:
        """Show a raster image (drawing, rendered sheet, scan, screenshot) to you visually.

        Use this to read engineering drawings or charts that are PNG/JPG images: it
        attaches the picture so you can read dimensions, callouts and legends directly.
        """
        try:
            data = await self.session.read_file(path)
        except taskbridge.Cancelled:
            raise
        except taskbridge.TaskError as exc:
            return f"error: {exc}"
        return self._image_return(path, data)

    async def write_file(self, path: str, content: str, append: bool = False) -> str:
        """Create or overwrite a file in the task container; parent folders are created automatically."""
        try:
            size = await self.session.write_file(path, content, append)
        except taskbridge.Cancelled:
            raise
        except taskbridge.TaskError as exc:
            return f"error: {exc}"
        return f"wrote {size} bytes to {path}"

    async def edit_file(self, path: str, old: str, new: str) -> str:
        """Replace exactly one occurrence of `old` with `new` in a UTF-8 text file."""
        try:
            data = await self.session.read_file(path)
        except taskbridge.Cancelled:
            raise
        except taskbridge.TaskError as exc:
            return f"error: {exc}"
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            return f"error: {path} is not UTF-8 text; use bash to edit it"
        count = text.count(old)
        if count == 0:
            return f"error: the text to replace was not found in {path}; read the file and copy it exactly"
        if count > 1:
            return f"error: that text appears {count} times in {path}; include more surrounding context"
        updated = text.replace(old, new, 1)
        try:
            size = await self.session.write_file(path, updated)
        except taskbridge.TaskError as exc:
            return f"error: {exc}"
        return f"edited {path} ({size} bytes)"

    async def set_summary(self, summary: str) -> str:
        """Save the current best final summary; it is sent if the task is cut off by the time limit."""
        self.session.final_message = (summary or "")[:1_000_000]
        return "summary saved"

    async def update_plan(self, steps: list[str]) -> str:
        """Record a short ordered plan for this task (local state only)."""
        self.plan = [str(s) for s in steps]
        return "plan:\n" + "\n".join(f"{i + 1}. {s}" for i, s in enumerate(self.plan))


def build_tools(session: taskbridge.Session, cfg: Any) -> list[Tool]:
    """Builds the pydantic-ai tool list for one task session."""
    kit = ToolKit(session, cfg)
    tools = [
        Tool(kit.bash, name="bash", description=kit.bash.__doc__),
        Tool(kit.read_file, name="read_file", description=kit.read_file.__doc__),
        Tool(kit.view_image, name="view_image", description=kit.view_image.__doc__),
        Tool(kit.write_file, name="write_file", description=kit.write_file.__doc__),
        Tool(kit.edit_file, name="edit_file", description=kit.edit_file.__doc__),
        Tool(kit.set_summary, name="set_summary", description=kit.set_summary.__doc__),
        Tool(kit.update_plan, name="update_plan", description=kit.update_plan.__doc__),
    ]
    if session.mcp_servers:
        from .mcp import MCPManager

        mcp = MCPManager(session)
        tools.extend(
            [
                Tool(mcp.list_servers, name="mcp_list_servers", description=mcp.list_servers.__doc__),
                Tool(mcp.list_tools, name="mcp_list_tools", description=mcp.list_tools.__doc__),
                Tool(mcp.call_tool, name="mcp_call", description=mcp.call_tool.__doc__),
            ]
        )
    return tools