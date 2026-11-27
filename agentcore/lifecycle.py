"""Runs the pydantic-ai agent for one task session and returns the final message."""

from __future__ import annotations

import asyncio

import taskbridge
from pydantic_ai import Agent
from pydantic_ai.messages import ModelResponse

from . import config, prompts, provider, tools

try:  # asyncio.TimeoutError is an alias of TimeoutError on 3.11+, keep both.
    _TIMEOUTS: tuple[type[BaseException], ...] = (asyncio.TimeoutError, TimeoutError)
except Exception:  # noqa: BLE001
    _TIMEOUTS = (TimeoutError,)


def _model_settings() -> dict:
    settings: dict = {"max_tokens": config.MAX_OUTPUT_TOKENS}
    if config.REASONING_EFFORT:
        settings["extra_body"] = {"reasoning_effort": config.REASONING_EFFORT}
    return settings


async def _report_usage(session: taskbridge.Session, messages) -> None:
    for message in messages:
        if not isinstance(message, ModelResponse):
            continue
        usage = getattr(message, "usage", None)
        if usage is None:
            continue
        try:
            await session.usage(
                config.MODEL_NAME,
                int(getattr(usage, "input_tokens", 0) or 0),
                int(getattr(usage, "output_tokens", 0) or 0),
                int(getattr(usage, "cache_read_tokens", 0) or 0),
            )
        except Exception:  # noqa: BLE001 - usage reporting must never fail the task
            pass


async def run_agent(session: taskbridge.Session) -> str:
    """Builds the agent (tools closed over the session) and runs one task."""
    model = provider.build_model()
    agent = Agent(
        model,
        system_prompt=prompts.system_prompt(session.workdir),
        tools=tools.build_tools(session, config),
    )

    left = session.time_left()
    if left is not None and config.MAX_TASK_SEC is not None:
        left = min(left, config.MAX_TASK_SEC)
    if left is not None and left <= 10:
        return session.final_message or "The time limit was reached before any work could be done."

    budget: float | None = None
    if left is not None:
        budget = max(5.0, left - config.WRAP_UP_SEC) if left > config.WRAP_UP_SEC else max(5.0, left)

    try:
        result = await agent.run(
            session.instruction, model_settings=_model_settings(), timeout=budget
        )
    except _TIMEOUTS:
        return (
            session.final_message
            or "Time expired before the agent produced a final summary. No deliverable summary is available."
        )
    except taskbridge.Cancelled:
        return session.final_message or "Task cancelled."
    except Exception as exc:  # noqa: BLE001 - surface model/tool failures as the final message
        detail = f"harness error: {type(exc).__name__}: {exc}"
        return (session.final_message + "\n\n" + detail) if session.final_message else detail

    await _report_usage(session, result.all_messages())
    output = getattr(result, "output", None)
    if isinstance(output, str) and output.strip():
        session.final_message = output
    return session.final_message or "Done."