"""`verify_deliverable`: the agent's own check on what it produced.

Wraps `agentcore/check.py`, which inspects the file and — for a script — runs it
in a scratch directory the way the task's grader will, then quotes the failure.

Sibling of codex: `codex-rs/core/src/user_verification`.
"""

from __future__ import annotations

import json

from pydantic_ai import RunContext

from ... import check
from ..runtime import ToolRuntime

VERIFY_DESCRIPTION = (
    "Check a deliverable you wrote. Reports what the file actually contains (zip entries, DOCX "
    "headings and word count, XLSX sheets, IFC schema and product count, PDF pages) and, for a "
    "Python script, runs it in a scratch directory with an output argument and reports whether it "
    "succeeds. Use it on every required path before you finish."
)

# Backwards-compatible name: the checker script lives in agentcore/check.py.
SCRIPT_PATH = check.SCRIPT_PATH


async def verify_deliverable(
    ctx: RunContext[ToolRuntime],
    paths: list[str] | None = None,
    run_python: bool = True,
) -> str:
    """Check what each deliverable contains, and whether a script runs."""
    rt = ctx.deps
    wanted = [str(path) for path in (paths or []) if str(path).strip()]
    if not wanted:
        wanted = list(rt.stages.deliverables)
    if not wanted:
        return "error: give at least one path to verify"

    chosen = wanted[: rt.cfg.CHECK_MAX_PATHS]
    results, failure = await check.run(
        rt.session,
        rt,
        chosen,
        run_python=run_python and rt.cfg.CHECK_RUN_PY,
        timeout_sec=rt.cfg.CHECK_TIMEOUT,
        selfcheck_paths=check.selfcheck_candidates(getattr(rt, "workdir", "/") or "/", chosen),
    )
    if failure:
        return failure
    lines = [json.dumps(result, ensure_ascii=False, default=str) for result in results]
    return rt.note("\n".join(lines))
