"""`bash`: run a command in the task container.

Sibling of codex: `codex-rs/core/src/tools/handlers/shell_spec.rs`. The PLE
protocol has no PTY and no session reuse (`exec` is one shot), so codex's
`tty`/`yield_time_ms`/`write_stdin` do not exist here; `workdir` and the output
budget do, and they are what saves round trips.
"""

from __future__ import annotations

import shlex

import taskbridge
from pydantic_ai import RunContext

from ...truncation import clip_middle
from ..runtime import ToolRuntime

BASH_DESCRIPTION = (
    "Run a bash command inside the task container and return its exit code and output. "
    "Each call starts a fresh shell: `cd` and exported variables do not survive, only files do, "
    "so use absolute paths or pass workdir. The container has no internet access."
)


async def bash(
    ctx: RunContext[ToolRuntime],
    command: str,
    workdir: str | None = None,
    timeout_sec: int = 120,
) -> str:
    """Run a bash command inside the task container and return its exit code and output."""
    rt = ctx.deps
    timeout = rt.clamp_timeout(timeout_sec)
    if workdir:
        command = f"cd -- {shlex.quote(workdir)} && {command}"
    try:
        result = await rt.session.exec(command, timeout)
    except taskbridge.Cancelled:
        raise
    except taskbridge.TaskError as exc:
        return f"error: {exc}"
    head = f"exit_code={result.get('exit_code')}"
    if result.get("timed_out"):
        head += " TIMED_OUT"
    if result.get("truncated"):
        head += " OUTPUT_TRUNCATED"
    output = result.get("output") or ""
    return rt.note(clip_middle(head + "\n" + output, rt.cfg.TOOL_OUTPUT_CHARS))
