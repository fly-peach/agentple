"""`save_selfcheck`: write the agent's own constraint checker and run it at once.

The constraint pass asked for `output/.selfcheck.py` in prose and the model never
wrote it, so the checks never happened. As a tool the loop is one call: the script
is written, executed, and the PASS/FAIL lines come straight back, which is what
makes "every hard limit PASS before you finish" actionable.
"""

from __future__ import annotations

import shlex

import taskbridge
from pydantic_ai import RunContext

from ...truncation import clip_middle
from ..runtime import ToolRuntime

SAVE_SELFCHECK_DESCRIPTION = (
    "Write and immediately run your own constraint checker. The script is saved as "
    "output/.selfcheck.py and executed; it should read the deliverable and print one line per limit "
    "(`name: measured=... limit=... PASS/FAIL`) and exit non-zero if any limit FAILs. "
    "The harness runs the saved script again at the verify phase, so keep it in sync with your work."
)

SCRIPT_NAME = ".selfcheck.py"


async def save_selfcheck(ctx: RunContext[ToolRuntime], script: str) -> str:
    """Write `output/.selfcheck.py` and run it, returning what it printed."""
    rt = ctx.deps
    text = script or ""
    if len(text) < 20:
        return "error: the script is empty; send the whole Python source"
    path = f"{(rt.workdir or '/').rstrip('/')}/output/{SCRIPT_NAME}"
    try:
        await rt.session.write_file(path, text)
    except taskbridge.Cancelled:
        raise
    except taskbridge.TaskError as exc:
        return f"error: could not write {path}: {exc}"

    command = f"cd {shlex.quote(path.rsplit('/', 1)[0])} && python3 {SCRIPT_NAME}"
    try:
        result = await rt.session.exec(command, rt.clamp_timeout(rt.cfg.CHECK_TIMEOUT))
    except taskbridge.Cancelled:
        raise
    except taskbridge.TaskError as exc:
        return f"error: wrote {path} but running it failed: {exc}"

    output = (result.get("output") or "").strip()
    fails = [
        line for line in output.splitlines()
        if "fail" in line.lower() and "pass" not in line.lower()
    ]
    head = (
        f"{path} exit_code={result.get('exit_code')}"
        + (f" | {len(fails)} FAIL line(s)" if fails else " | no FAIL lines")
    )
    if result.get("timed_out"):
        head += " TIMED_OUT"
    body = clip_middle(head + "\n" + output, rt.cfg.TOOL_OUTPUT_CHARS)
    if result.get("exit_code") and not fails:
        body += "\nThe script exited non-zero without printing a FAIL line; print one line per limit."
    return rt.note(body)
