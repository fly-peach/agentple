"""Runtime configuration, read from the evaluator's environment.

The evaluator injects the same variable names for every sponsored model, so the
harness never hard-codes a provider or a key. Every knob below has a default
that is safe for the six-hour PLE budget; nothing here is required to run.

Sibling of codex: `codex-rs/core/src/config` (the subset this harness needs).
"""

from __future__ import annotations

import os


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, "") or default)
    except ValueError:
        return default


def _float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, "") or default)
    except ValueError:
        return default


# --- model ---------------------------------------------------------------
MODEL_NAME: str = os.environ.get("MODEL_NAME") or os.environ.get("MODEL_API") or "unknown"
BASE_URL: str = (
    os.environ.get("MODEL_BASE_URL") or os.environ.get("OPENAI_BASE_URL") or ""
)
API_KEY: str = os.environ.get("MODEL_API_KEY") or os.environ.get("OPENAI_API_KEY") or ""

MAX_OUTPUT_TOKENS: int = _int("MAX_OUTPUT_TOKENS", 32000)
# Per-request timeout. A stalled request must not eat the task budget: the
# request is abandoned and retried instead (codex: responses_retry.rs).
REQUEST_TIMEOUT: float = _float("REQUEST_TIMEOUT", 300.0)
# Wall-clock deadline for one request including every retry, so a retrying
# request cannot eat the budget either.
MODEL_REQUEST_TIMEOUT: float = _float("MODEL_REQUEST_TIMEOUT", 600.0)
MODEL_CONNECT_TIMEOUT: float = _float("MODEL_CONNECT_TIMEOUT", 10.0)
MODEL_WRITE_TIMEOUT: float = _float("MODEL_WRITE_TIMEOUT", 60.0)
MODEL_MAX_ATTEMPTS: int = _int("MODEL_MAX_ATTEMPTS", 5)
MODEL_RETRY_DELAY: float = _float("MODEL_RETRY_DELAY", 2.0)
MODEL_RETRY_MAX_DELAY: float = _float("MODEL_RETRY_MAX_DELAY", 30.0)
# Sent as a request-body field only when set, to avoid provider-specific 400s.
REASONING_EFFORT: str = os.environ.get("REASONING_EFFORT", "").strip()
# Advertised to pydantic-ai so the model profile (and context math) is accurate.
CONTEXT_WINDOW: int = _int("CONTEXT_WINDOW", 131072)

# --- run budget ----------------------------------------------------------
WRAP_UP_SEC: float = _float("WRAP_UP_SEC", 180.0)
# Optional self-imposed cap for fast local iteration; None uses the task limit.
MAX_TASK_SEC: float | None = _float("MAX_TASK_SEC", 0.0) or None
# Model-request cap. pydantic-ai defaults this to 50, which a six-hour task blows
# through; the wall-clock deadline is the real budget (codex has no request cap).
MAX_MODEL_REQUESTS: int | None = _int("MAX_MODEL_REQUESTS", 0) or None
# PLE allows at most 8 concurrent action frames.
MAX_CONCURRENCY: int = _int("MAX_CONCURRENCY", 8)

# --- tool behaviour ------------------------------------------------------
TOOL_OUTPUT_CHARS: int = _int("TOOL_OUTPUT_CHARS", 20000)
BASH_MAX_SEC: int = _int("BASH_MAX_SEC", 600)
MAX_READ_BYTES: int = _int("MAX_READ_BYTES", 8 * 1024 * 1024)
IMAGE_MAX_SIDE: int = _int("IMAGE_MAX_SIDE", 1568)
IMAGE_MAX_BYTES: int = _int("IMAGE_MAX_BYTES", 6_000_000)

# --- run phases (codex: context/rollout_budget.rs) -----------------------
# Fraction of the task budget at which each phase starts.
STAGE_BUILD_AT: float = _float("STAGE_BUILD_AT", 0.15)
STAGE_WRITE_AT: float = _float("STAGE_WRITE_AT", 0.50)
STAGE_VERIFY_AT: float = _float("STAGE_VERIFY_AT", 0.75)
STAGE_FINAL_AT: float = _float("STAGE_FINAL_AT", 0.90)
# Derived requirement list: injected into the write/verify notes when the model
# has not recorded its own. Turn off to measure what it is worth.
REQUIREMENTS: bool = os.environ.get("REQUIREMENTS", "1").strip() not in ("", "0", "false")
# A short derived list narrows the model's attention instead of widening it (a
# two-line list on a prose instruction scored 0.03 where no list scored 0.39), so
# only a list at least this long is injected; below it the model is asked to
# derive its own.
REQUIREMENTS_MIN: int = _int("REQUIREMENTS_MIN", 4)
# Record-absence audit: when the instruction turns on a governing procedure,
# require an inventory of the records it names, each marked present/absent.
RECORD_AUDIT: bool = os.environ.get("RECORD_AUDIT", "1").strip() not in ("", "0", "false")
# Numeric-constraint pass: ask the agent to encode the limits as output/.selfcheck.py,
# which the harness then runs itself at the verify phase.
CONSTRAINT_PASS: bool = os.environ.get("CONSTRAINT_PASS", "1").strip() not in ("", "0", "false")
# While the final phase repeats, re-probe the deliverables at most this often.
PROBE_MIN_SEC: float = _float("PROBE_MIN_SEC", 30.0)
# Self-check at the verify phase: inspect each deliverable, and run a script one
# in a scratch directory the way the grader will.
CHECK_RUN_PY: bool = os.environ.get("CHECK_RUN_PY", "1").strip() not in ("", "0", "false")
CHECK_TIMEOUT: int = _int("CHECK_TIMEOUT", 90)
CHECK_MAX_PATHS: int = _int("CHECK_MAX_PATHS", 4)

# --- context compaction (codex: core/src/compact.rs) ---------------------
COMPACT_AT: float = _float("COMPACT_AT", 0.72)
COMPACT_HARD_AT: float = _float("COMPACT_HARD_AT", 0.88)
COMPACT_KEEP_TURNS: int = _int("COMPACT_KEEP_TURNS", 6)
COMPACT_TAIL_TURNS: int = _int("COMPACT_TAIL_TURNS", 2)
COMPACT_TOOL_CHARS: int = _int("COMPACT_TOOL_CHARS", 1500)
COMPACT_ARGS_CHARS: int = _int("COMPACT_ARGS_CHARS", 400)
COMPACT_MIN_STEPS: int = _int("COMPACT_MIN_STEPS", 5)
COMPACT_MAX_TIMES: int = _int("COMPACT_MAX_TIMES", 6)
COMPACT_MODEL_TIMEOUT: float = _float("COMPACT_MODEL_TIMEOUT", 90.0)
COMPACT_MIN_TIME_LEFT: float = _float("COMPACT_MIN_TIME_LEFT", 240.0)
# Never summarise a tiny history: below this many estimated tokens the trim is
# the whole story and a summary call is wasted wall clock.
COMPACT_MIN_TOKENS: int = _int("COMPACT_MIN_TOKENS", 8000)
COMPACTION_INPUT_CHARS: int = _int("COMPACTION_INPUT_CHARS", 60000)
COMPACT_SUMMARY_TOKENS: int = _int("COMPACT_SUMMARY_TOKENS", 16000)

# --- observability -------------------------------------------------------
LOG_LEVEL: str = os.environ.get("LOG_LEVEL", "INFO").upper()
# One JSON line per model/tool/phase event, on stderr and on the protocol.
LOG_STEPS: bool = os.environ.get("LOG_STEPS", "1").strip() not in ("", "0", "false")
LOG_ARG_CHARS: int = _int("LOG_ARG_CHARS", 600)
LOG_RESULT_CHARS: int = _int("LOG_RESULT_CHARS", 300)
