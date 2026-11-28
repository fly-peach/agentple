"""Token usage reported back to the evaluator over the protocol.

The protocol wants one `usage` frame per model response. Reporting per response
rather than once at the end means a run that is cancelled or times out still
reports what it spent.

Sibling of codex: `codex-rs/otel` token accounting, carried over the PLE
`usage` frame instead.
"""

from __future__ import annotations

import logging
from typing import Any

from . import config

logger = logging.getLogger(__name__)


async def report_response(session: Any, response: Any) -> None:
    """Reports the usage of one `ModelResponse`; never raises."""
    usage = getattr(response, "usage", None)
    if usage is None:
        logger.debug("no usage on response")
        return
    await report_counts(
        session,
        input_tokens=getattr(usage, "input_tokens", 0),
        output_tokens=getattr(usage, "output_tokens", 0),
        cache_read_tokens=getattr(usage, "cache_read_tokens", 0),
    )


async def report_counts(
    session: Any,
    *,
    input_tokens: int = 0,
    output_tokens: int = 0,
    cache_read_tokens: int = 0,
) -> None:
    """Reports one usage frame; never raises."""
    try:
        await session.usage(
            config.MODEL_NAME,
            int(input_tokens or 0),
            int(output_tokens or 0),
            int(cache_read_tokens or 0),
        )
    except Exception as exc:  # noqa: BLE001 - usage reporting must never fail a task
        logger.debug("usage frame failed: %s", exc)
