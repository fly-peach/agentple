"""Fakes that let the harness run offline: a protocol session and a RunContext."""

from __future__ import annotations

import io
from typing import Any

import taskbridge
from pydantic_ai.models.test import TestModel
from pydantic_ai.tools import RunContext
from pydantic_ai.usage import RunUsage

from agentcore.tools.runtime import ToolRuntime


def png_bytes(width: int = 64, height: int = 48, colour: tuple[int, int, int] = (200, 0, 0)) -> bytes:
    """Returns a small PNG, so image paths are exercised without fixtures."""
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (width, height), colour).save(buffer, format="PNG")
    return buffer.getvalue()


class FakeSession:
    """Stands in for `taskbridge.Session` against an in-memory file system."""

    workdir = "/filesystem"
    instruction = "Build the model and write /filesystem/out.txt"

    def __init__(
        self,
        files: dict[str, bytes] | None = None,
        mcp_servers: list[dict[str, Any]] | None = None,
        time_left: float | None = 3600.0,
    ):
        self.files: dict[str, bytes] = dict(files or {})
        self.mcp_servers = list(mcp_servers or [])
        self.time_left_value = time_left
        self.final_message = ""
        self.usage_frames: list[tuple[str, int, int, int]] = []
        self.log_frames: list[str] = []
        self.commands: list[tuple[str, int]] = []

    def time_left(self) -> float | None:
        return self.time_left_value

    async def exec(self, command: str, timeout_sec: int = 120) -> dict[str, Any]:
        self.commands.append((command, timeout_sec))
        if command.startswith("rm -f -- "):
            self.files.pop(command[len("rm -f -- ") :], None)
            return {"exit_code": 0, "output": "", "timed_out": False}
        return {"exit_code": 0, "output": "ok", "timed_out": False}

    async def read_file(self, path: str) -> bytes:
        if path not in self.files:
            raise taskbridge.TaskError(f"no such file: {path}")
        return self.files[path]

    async def write_file(self, path: str, content: str, append: bool = False) -> int:
        data = content.encode("utf-8")
        if append and path in self.files:
            data = self.files[path] + data
        self.files[path] = data
        return len(data)

    async def usage(
        self,
        model: str,
        input_tokens: int = 0,
        output_tokens: int = 0,
        cache_read_tokens: int = 0,
    ) -> None:
        self.usage_frames.append((model, input_tokens, output_tokens, cache_read_tokens))

    async def log(self, text: str) -> None:
        self.log_frames.append(text)


def make_runtime(session: FakeSession | None = None, **kwargs: Any) -> ToolRuntime:
    """Builds a ToolRuntime over a fake session."""
    session = session or FakeSession()
    return ToolRuntime(
        session=session,
        instruction=session.instruction,
        workdir=session.workdir,
        **kwargs,
    )


def make_ctx(runtime: ToolRuntime, messages: list[Any] | None = None) -> RunContext[ToolRuntime]:
    """Builds a RunContext the handlers can be called with directly."""
    ctx: RunContext[ToolRuntime] = RunContext(
        deps=runtime, model=TestModel(), usage=RunUsage()
    )
    ctx.messages = list(messages or [])
    return ctx
