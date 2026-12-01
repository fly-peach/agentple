"""The capability that keeps the run alive: history compaction and budget notes.

Two stages, as in codex:

1. **Deterministic trim** (`context/history.py`) — always safe, never calls a
   model, squeezes everything before the recent turns.
2. **Model summary** (`core/src/compact.rs`) — only near the hard threshold and
   only with enough wall-clock budget left: the trimmed transcript is summarised
   by the same model and history is rebuilt as *task instruction + summary +
   recent turns*.

Nothing here may drop the task instruction: a PLE task that forgets its own
statement cannot recover, unlike a coding session.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, replace
from typing import Any

from pydantic_ai import Agent, RunContext, UsageLimits
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.messages import ModelRequest, UserPromptPart

from .. import check as check_mod
from .. import config, obs, usage as usage_mod
from ..prompts import instructions
from . import audit as audit_mod
from . import constraints as constraints_mod
from . import budget as budget_mod
from . import estimate, history, stages

logger = logging.getLogger(__name__)


@dataclass
class CompactionState:
    """Per-run counters, so compaction cannot thrash."""

    steps: int = 0
    last_step: int = -10_000
    trims: int = 0
    summaries: int = 0


def fresh_history(runtime: Any) -> list[Any]:
    """Builds a fresh context window: the task statement plus the carried summary.

    Codex starts a new window empty; a PLE task cannot, because the instruction
    itself lives in the history being dropped.
    """
    summary = (runtime.notes.pop("reset_summary", "") or "").strip()
    content = runtime.instruction.strip()
    if summary:
        content += "\n\nProgress carried into this window:\n" + summary
    return [ModelRequest(parts=[UserPromptPart(content=content)])]


@dataclass
class ContextManager(AbstractCapability[Any]):
    """Compacts history and injects the time/context reminder.

    Reads its session and counters from `ctx.deps` (the `ToolRuntime`), so one
    instance can serve a whole run without holding state of its own.
    """

    # --- hooks -----------------------------------------------------------

    async def before_model_request(
        self, ctx: RunContext[Any], request_context: Any
    ) -> Any:
        """Trims/summarises history when needed, then adds the budget note."""
        state = getattr(ctx.deps, "compaction", None) or CompactionState()
        state.steps += 1
        step = state.steps

        notes = getattr(ctx.deps, "notes", {})
        if notes.pop("reset_requested", False):
            fresh = fresh_history(ctx.deps)
            ctx.messages[:] = fresh
            request_context.messages = list(fresh)
            used = 0.0
            logger.info("new context window at step %d", step)
        else:
            used = self._used_fraction(ctx)
            trimmed = await self._maybe_compact(ctx, state, step, used)
            if trimmed is not None:
                ctx.messages[:] = trimmed
                request_context.messages = list(trimmed)

        request_context.messages = budget_mod.attach_budget(
            list(request_context.messages), ctx.remaining_time(), used, step
        )
        phase_note = await self._phase_note(ctx)
        request_context.messages = budget_mod.attach_note(
            list(request_context.messages), phase_note
        )
        return request_context

    async def after_model_request(
        self, ctx: RunContext[Any], *, request_context: Any, response: Any
    ) -> Any:
        """Reports each response's usage to the evaluator and to the step log."""
        session = getattr(ctx.deps, "session", None)
        if session is not None:
            await usage_mod.report_response(session, response)
        usage = getattr(response, "usage", None)
        await obs.record_and_send(
            session,
            "model",
            step=getattr(getattr(ctx.deps, "compaction", None), "steps", None),
            request=getattr(ctx, "run_step", None),
            input_tokens=getattr(usage, "input_tokens", None),
            output_tokens=getattr(usage, "output_tokens", None),
            cache_read_tokens=getattr(usage, "cache_read_tokens", None),
            context_pct=round((ctx.context_window_used or 0.0) * 100, 1),
            seconds_left=None if ctx.remaining_time() is None else int(ctx.remaining_time()),
        )
        return response

    async def before_tool_execute(
        self, ctx: RunContext[Any], *, call: Any, tool_def: Any, args: Any
    ) -> Any:
        """Records when a tool call started, so its duration can be logged."""
        notes = getattr(ctx.deps, "notes", None)
        if isinstance(notes, dict):
            notes[f"started:{call.tool_call_id}"] = time.monotonic()
        return args

    async def after_tool_execute(
        self, ctx: RunContext[Any], *, call: Any, tool_def: Any, args: Any, result: Any
    ) -> Any:
        """Logs one tool call: name, arguments, result size and duration."""
        notes = getattr(ctx.deps, "notes", {})
        started = notes.pop(f"started:{call.tool_call_id}", None) if isinstance(notes, dict) else None
        session = getattr(ctx.deps, "session", None)
        await obs.record_and_send(
            session,
            "tool",
            tool=getattr(call, "tool_name", None),
            args=obs.clip(args, config.LOG_ARG_CHARS),
            **obs.describe_result(result),
            seconds=None if started is None else round(time.monotonic() - started, 2),
            step=getattr(getattr(ctx.deps, "compaction", None), "steps", None),
        )
        return result

    # --- internals -------------------------------------------------------

    async def _phase_note(self, ctx: RunContext[Any]) -> str:
        """Runs the phase schedule: probe the deliverables, announce the phase.

        The probe is what makes the schedule independent of the model: at the
        write and verify boundaries the harness itself looks at the filesystem
        and names what is still missing.
        """
        tracker = getattr(ctx.deps, "stages", None)
        if tracker is None:
            return ""
        cfg = getattr(ctx.deps, "cfg", config)
        left = ctx.remaining_time()
        phase = tracker.phase(left, cfg)

        # Probe on the existing cadence: each phase once, then at most
        # PROBE_MIN_SEC apart while the final phase repeats.
        probed = tracker.should_probe(phase, getattr(cfg, "PROBE_MIN_SEC", 30.0))
        if probed:
            await stages.probe(ctx.deps.session, tracker, timeout_sec=30)

        # A deliverable on disk is the moment the "write" discipline matters, so
        # escalate to it even if the budget has not reached the write boundary:
        # otherwise a fast run gets no steering at all.
        if phase in ("survey", "build") and tracker.present:
            phase = "write"

        if not tracker.should_announce(phase):
            return ""
        checklist = getattr(ctx.deps, "checklist", None) or []
        source = "recorded"
        if not checklist:
            # A bullet-heavy instruction is a specification, not a work order:
            # quoting its field lists back would be noise, so only a prose
            # instruction supplies a derived list.
            if getattr(cfg, "REQUIREMENTS", True) and not getattr(
                ctx.deps, "requirements_from_bullets", False
            ):
                suggested = getattr(ctx.deps, "suggested_requirements", None) or []
                if len(suggested) >= int(getattr(cfg, "REQUIREMENTS_MIN", 4)):
                    checklist = suggested
            source = "instruction" if checklist else "none"
        if probed:
            checks = await self._self_check(ctx, phase, tracker, cfg)
            tracker.check_lines = checks
        else:
            checks = list(tracker.check_lines)
        audit_text = ""
        if (
            getattr(cfg, "RECORD_AUDIT", True)
            and getattr(ctx.deps, "needs_record_audit", False)
            and tracker.should_audit(phase)
        ):
            audit_text = audit_mod.block(phase)
        constraints_text = ""
        if (
            getattr(cfg, "CONSTRAINT_PASS", True)
            and getattr(ctx.deps, "needs_constraints", False)
            and tracker.should_constraints(phase)
        ):
            constraints_text = constraints_mod.block(phase)
        note = stages.build_note(
            phase, left, tracker, checklist, checks, source, audit_text, constraints_text
        )
        if note:
            await obs.record_and_send(
                getattr(ctx.deps, "session", None),
                "phase",
                phase=phase,
                seconds_left=None if left is None else int(left),
                missing=len(tracker.missing),
                stale=len(tracker.stale),
                requirements=len(checklist),
                requirements_source=source,
                audit=bool(audit_text),
                constraints=bool(constraints_text),
                steps=getattr(getattr(ctx.deps, "compaction", None), "steps", None),
            )
        return note

    @staticmethod
    def _used_fraction(ctx: RunContext[Any]) -> float:
        """Context fraction in use: the provider's count, else an estimate."""
        fraction = ctx.context_window_used
        if fraction is not None:
            return min(1.0, max(0.0, fraction))
        window = getattr(ctx.model, "context_window", None) or config.CONTEXT_WINDOW
        estimated = estimate.window_fraction(ctx.messages, window)
        return min(1.0, max(0.0, estimated or 0.0))

    def _due(self, ctx: RunContext[Any], state: CompactionState, step: int, used: float) -> bool:
        """Whether compaction should run on this step."""
        if used < config.COMPACT_AT:
            return False
        if state.trims >= config.COMPACT_MAX_TIMES:
            return False
        if step - state.last_step < config.COMPACT_MIN_STEPS:
            return False
        if estimate.estimate_tokens(ctx.messages) < config.COMPACT_MIN_TOKENS:
            return False
        left = ctx.remaining_time()
        return left is None or left >= config.COMPACT_MIN_TIME_LEFT

    async def _maybe_compact(
        self,
        ctx: RunContext[Any],
        state: CompactionState,
        step: int,
        used: float,
    ) -> list[Any] | None:
        """Returns the rewritten history, or None when nothing changed."""
        if not self._due(ctx, state, step, used):
            return None

        messages = list(ctx.messages)
        trimmed, changed = history.trim_history(
            messages,
            keep_turns=config.COMPACT_KEEP_TURNS,
            tool_chars=config.COMPACT_TOOL_CHARS,
            args_chars=config.COMPACT_ARGS_CHARS,
        )
        state.last_step = step
        if changed:
            state.trims += 1
            logger.info(
                "compaction trim: %d -> %d messages, %.0f%% of context used, step %d",
                len(messages),
                len(trimmed),
                used * 100,
                step,
            )

        if used < config.COMPACT_HARD_AT:
            return trimmed if changed else None

        summary = await self._summarise(ctx, trimmed)
        if not summary:
            return trimmed if changed else None
        state.summaries += 1
        rebuilt = self._rebuild(trimmed, summary)
        logger.info(
            "compaction summary: %d -> %d messages, step %d",
            len(messages),
            len(rebuilt),
            step,
        )
        return rebuilt

    async def _self_check(
        self, ctx: RunContext[Any], phase: str, tracker: Any, cfg: Any
    ) -> list[str]:
        """Inspects the deliverables already on disk at the verify and final phases.

        This is what turns a broken deliverable into a line the model can act on:
        the harness runs a script deliverable the way the grader will and quotes
        the failure, instead of leaving the model to trust its own summary. It
        runs from the write phase on, so a run that never reaches verify still
        gets told what is wrong.
        """
        if phase not in ("write", "verify", "final") or not tracker.present:
            return []
        paths = tracker.present[: int(getattr(cfg, "CHECK_MAX_PATHS", 4))]
        results, failure = await check_mod.run(
            ctx.deps.session,
            ctx.deps,
            paths,
            run_python=bool(getattr(cfg, "CHECK_RUN_PY", True)),
            timeout_sec=int(getattr(cfg, "CHECK_TIMEOUT", 90)),
            selfcheck_paths=check_mod.selfcheck_candidates(
                getattr(ctx.deps, "workdir", "/") or "/", paths
            ),
        )
        if failure:
            return [failure]
        lines = check_mod.verdict_lines(results)
        broken = check_mod.failures(results)
        await obs.record_and_send(
            getattr(ctx.deps, "session", None),
            "selfcheck",
            checked=len(results),
            broken=[str(item.get("path")) for item in broken],
            verdicts=lines,
        )
        return lines

    async def _summarise(self, ctx: RunContext[Any], messages: list[Any]) -> str:
        """Summarises the trimmed transcript with the running model."""
        transcript = history.transcript(
            messages,
            tool_chars=config.COMPACT_TOOL_CHARS,
            args_chars=config.COMPACT_ARGS_CHARS,
            limit=config.COMPACTION_INPUT_CHARS,
        )
        prompt = transcript
        agent = Agent(ctx.model, instructions=instructions.COMPACTION, retries=0)
        try:
            result = await agent.run(
                prompt,
                model_settings={"max_tokens": config.COMPACT_SUMMARY_TOKENS},
                usage_limits=UsageLimits(request_limit=2),
                timeout=config.COMPACT_MODEL_TIMEOUT,
            )
        except Exception as exc:  # noqa: BLE001 - fall back to the deterministic trim
            logger.warning("compaction summary failed: %s: %s", type(exc).__name__, exc)
            return ""
        session = getattr(ctx.deps, "session", None)
        if session is not None:
            try:
                run_usage = result.usage
            except Exception:  # noqa: BLE001
                run_usage = None
            if run_usage is not None:
                await usage_mod.report_counts(
                    session,
                    input_tokens=getattr(run_usage, "input_tokens", 0),
                    output_tokens=getattr(run_usage, "output_tokens", 0),
                    cache_read_tokens=getattr(run_usage, "cache_read_tokens", 0),
                )
        return (getattr(result, "output", "") or "").strip()

    @staticmethod
    def _rebuild(messages: list[Any], summary: str) -> list[Any]:
        """Rebuilds history as instruction + summary + the most recent turns.

        The summary rides inside the first request of the kept tail so the history
        keeps alternating requests and responses.
        """
        head = messages[0]
        keep = history.tail_start(messages, config.COMPACT_TAIL_TURNS)
        tail = [message for message in messages[keep:] if message is not head]
        note = UserPromptPart(content=instructions.summary_message(summary))
        for index, message in enumerate(tail):
            if getattr(message, "kind", "") == "request":
                tail[index] = replace(message, parts=[note, *message.parts])
                return [head, *tail]
        return [head, ModelRequest(parts=[note]), *tail]
