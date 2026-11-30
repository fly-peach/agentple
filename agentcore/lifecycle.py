"""Runs the pydantic-ai agent for one task session and returns the final message.

This is the only module that knows about both pydantic-ai and the PLE protocol:
it builds the runtime, the model, the tool surface and the capabilities, runs
one agent loop under the task deadline, and turns every failure mode into a
`final_message` the evaluator can score.

Sibling of codex: `codex-rs/core/src/session` (the run loop) — much smaller,
because the PLE protocol owns the sandbox and the turn framing.
"""

from __future__ import annotations

import asyncio
import logging

import taskbridge
from pydantic_ai import Agent
from pydantic_ai.capabilities import RetryOnModelErrors
from pydantic_ai.usage import UsageLimits

from . import config, provider, tools
from .context import audit as audit_mod
from .context import constraints as constraints_mod
from .context import requirements as requirements_mod
from .context import stages as stages_mod
from .context.compaction import ContextManager
from .prompts import instructions as prompt_text
from .tools.runtime import ToolRuntime

logging.basicConfig(
    level=getattr(logging, config.LOG_LEVEL, logging.INFO),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("agentple")

# asyncio.TimeoutError is an alias of TimeoutError on 3.11+; keep both.
_TIMEOUTS: tuple[type[BaseException], ...] = (asyncio.TimeoutError, TimeoutError)

_EXPIRED = (
    "Time expired before the agent produced a final summary."
    " No deliverable summary is available."
)


def _model_settings() -> dict:
    """Model settings, omitting provider-specific fields unless configured."""
    settings: dict = {"max_tokens": config.MAX_OUTPUT_TOKENS}
    if config.REQUEST_TIMEOUT > 0:
        settings["timeout"] = config.REQUEST_TIMEOUT
    if config.MODEL_REQUEST_TIMEOUT > 0:
        settings["request_timeout"] = config.MODEL_REQUEST_TIMEOUT
    if config.REASONING_EFFORT:
        settings["extra_body"] = {"reasoning_effort": config.REASONING_EFFORT}
    return settings


def _usage_limits() -> UsageLimits:
    """No request cap: the task deadline is the budget.

    pydantic-ai defaults `request_limit` to 50, which a six-hour task exceeds;
    caps default to None here so only the wall clock stops the run.
    """
    return UsageLimits(
        request_limit=config.MAX_MODEL_REQUESTS,
        input_tokens_limit=None,
        output_tokens_limit=None,
        total_tokens_limit=None,
    )


def _seconds_left(session: taskbridge.Session) -> float | None:
    """Remaining task seconds, clamped by an optional self-imposed cap."""
    left = session.time_left()
    if left is not None and config.MAX_TASK_SEC is not None:
        left = min(left, config.MAX_TASK_SEC)
    return left


def _agent_budget(left: float | None) -> float | None:
    """Reserves `WRAP_UP_SEC` of the task budget for the final answer."""
    if left is None:
        return None
    if left > config.WRAP_UP_SEC:
        return max(5.0, left - config.WRAP_UP_SEC)
    return max(5.0, left)


def build_capabilities() -> list:
    """Builds the capabilities every run gets.

    `ContextManager` compacts history and reminds the model of its budget;
    `RetryOnModelErrors` retries transient model failures (rate limits, 5xx,
    dropped connections) with backoff instead of failing the task.
    """
    return [
        ContextManager(),
        RetryOnModelErrors(
            max_attempts=config.MODEL_MAX_ATTEMPTS,
            initial_delay=config.MODEL_RETRY_DELAY,
            max_delay=config.MODEL_RETRY_MAX_DELAY,
        ),
    ]


def build_agent(runtime: ToolRuntime) -> Agent:
    """Builds the agent for one task session."""
    return Agent(
        provider.build_model(),
        system_prompt=prompt_text.system_prompt(runtime.workdir),
        deps_type=ToolRuntime,
        tools=tools.build_tools(runtime),
        capabilities=build_capabilities(),
        retries=2,
        max_concurrency=config.MAX_CONCURRENCY,
    )


async def run_agent(session: taskbridge.Session) -> str:
    """Runs one task and returns the message the evaluator should score."""
    runtime = ToolRuntime(
        session=session,
        instruction=session.instruction,
        workdir=session.workdir or "/",
    )
    left = _seconds_left(session)
    runtime.stages.total_sec = left
    runtime.stages.deliverables = stages_mod.extract_deliverables(
        session.instruction, runtime.workdir
    )
    runtime.suggested_requirements = requirements_mod.extract(session.instruction)
    runtime.requirements_from_bullets = requirements_mod.uses_bullets(session.instruction)
    runtime.needs_record_audit = audit_mod.needs_audit(session.instruction)
    runtime.needs_constraints = constraints_mod.needs_constraint_pass(session.instruction)
    if left is not None and left <= 10:
        return session.final_message or "The time limit was reached before any work could be done."

    agent = build_agent(runtime)
    budget = _agent_budget(left)

    try:
        result = await agent.run(
            session.instruction,
            deps=runtime,
            model_settings=_model_settings(),
            usage_limits=_usage_limits(),
            timeout=budget,
        )
    except _TIMEOUTS:
        logger.warning("run hit the agent deadline after %d steps", runtime.compaction.steps)
        return session.final_message or _EXPIRED
    except taskbridge.Cancelled:
        logger.info("run cancelled after %d steps", runtime.compaction.steps)
        return session.final_message or "Task cancelled."
    except Exception as exc:  # noqa: BLE001 - surface failures as the final message
        logger.exception("harness error")
        detail = f"harness error: {type(exc).__name__}: {exc}"
        return (session.final_message + "\n\n" + detail) if session.final_message else detail

    output = getattr(result, "output", None)
    if isinstance(output, str) and output.strip():
        session.final_message = output
    return session.final_message or "Done."
