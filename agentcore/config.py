"""Runtime configuration, read from the evaluator's environment.

The evaluator injects the same variable names for every sponsored model, so the
harness never hard-codes a provider or a key.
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


MODEL_NAME: str = os.environ.get("MODEL_NAME") or os.environ.get("MODEL_API") or "unknown"
BASE_URL: str = (
    os.environ.get("MODEL_BASE_URL") or os.environ.get("OPENAI_BASE_URL") or ""
)
API_KEY: str = os.environ.get("MODEL_API_KEY") or os.environ.get("OPENAI_API_KEY") or ""

MAX_OUTPUT_TOKENS: int = _int("MAX_OUTPUT_TOKENS", 32000)
WRAP_UP_SEC: float = _float("WRAP_UP_SEC", 180.0)
TOOL_OUTPUT_CHARS: int = _int("TOOL_OUTPUT_CHARS", 20000)

# Optional self-imposed cap for fast local iteration; None means use the task limit.
MAX_TASK_SEC: float | None = _float("MAX_TASK_SEC", 0.0) or None

# Optional reasoning effort (sent as a request-body field only when set, to avoid
# provider-specific 400s on endpoints that do not accept it).
REASONING_EFFORT: str = os.environ.get("REASONING_EFFORT", "").strip()

# Context window advertised to pydantic-ai so the model profile is accurate.
CONTEXT_WINDOW: int = _int("CONTEXT_WINDOW", 131072)