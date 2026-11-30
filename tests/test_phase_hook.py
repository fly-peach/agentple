"""The phase schedule end to end through the capability hook."""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import unittest

from pydantic_ai.messages import ModelRequest, UserPromptPart
from pydantic_ai.models import ModelRequestContext, ModelRequestParameters
from pydantic_ai.models.test import TestModel

from agentcore.context.compaction import ContextManager
from tests.fakes import make_ctx, make_runtime


def request_context() -> ModelRequestContext:
    return ModelRequestContext(
        model=TestModel(call_tools=[]),
        messages=[ModelRequest(parts=[UserPromptPart(content="TASK")])],
        model_settings=None,
        model_request_parameters=ModelRequestParameters(),
    )


def last_note(context: ModelRequestContext) -> str:
    parts = getattr(context.messages[-1], "parts", ())
    return " ".join(str(getattr(part, "content", "")) for part in parts)


class PhaseHookTest(unittest.TestCase):
    def setUp(self):
        self.runtime = make_runtime()
        self.runtime.stages.total_sec = 100.0
        self.runtime.stages.deliverables = ["/filesystem/out.doc"]
        self.execs: list[str] = []
        runtime = self.runtime

        async def fake_exec(command, timeout_sec=120):
            self.execs.append(command)
            return {"exit_code": 0, "output": "0 /filesystem/out.doc\n"}

        runtime.session.exec = fake_exec

    def hook(self, seconds_left: float):
        ctx = make_ctx(self.runtime)
        ctx.deadline = dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=seconds_left)
        return asyncio.run(ContextManager().before_model_request(ctx, request_context()))

    def test_write_phase_demands_the_missing_deliverable(self):
        context = self.hook(40.0)  # 60% of the budget spent
        note = last_note(context)
        self.assertIn("[phase write]", note)
        self.assertIn("/filesystem/out.doc", note)
        self.assertTrue(any("wc -c" in command for command in self.execs))

    def test_verify_phase_restates_the_checklist(self):
        self.runtime.checklist = ["State the governing clause"]
        self.runtime.stages.deliverables = []
        note = last_note(self.hook(20.0))
        self.assertIn("[phase verify]", note)
        self.assertIn("State the governing clause", note)

    def test_a_short_derived_list_is_not_injected(self):
        # A two-line list narrows what the model writes; ask it to derive its own.
        self.runtime.stages.deliverables = []
        self.runtime.suggested_requirements = ["Tell me whether we can commit", "Save it as a memo"]
        note = last_note(self.hook(40.0))
        self.assertIn("call save_checklist with every", note)
        self.assertNotIn("Tell me whether we can commit", note)

    def test_a_full_derived_list_is_injected(self):
        self.runtime.stages.deliverables = []
        self.runtime.suggested_requirements = [f"Requirement line {index} with words" for index in range(5)]
        note = last_note(self.hook(40.0))
        self.assertIn("NOT exhaustive", note)
        self.assertIn("Requirement line 0", note)

    def test_final_phase_repeats_every_request(self):
        first = last_note(self.hook(5.0))
        second = last_note(self.hook(4.0))
        self.assertIn("[phase final]", first)
        self.assertIn("[phase final]", second)

    def test_self_check_runs_at_the_probe_cadence(self):
        # The repeating final phase re-probes every PROBE_MIN_SEC, not every
        # request: each self-check executes the model's script, so it must not
        # run once per turn.
        runs = {"checks": 0}
        runtime = self.runtime

        async def counting_exec(command, timeout_sec=120):
            if "agentple_check.py" in command:
                runs["checks"] += 1
                return {
                    "exit_code": 0,
                    "output": json.dumps(
                        {"path": "/filesystem/out.doc", "verdict": "ok"}
                    ),
                }
            return {"exit_code": 0, "output": "120 /filesystem/out.doc\n"}

        runtime.session.exec = counting_exec
        first = last_note(self.hook(5.0))
        self.hook(4.5)
        self.assertEqual(runs["checks"], 1)
        self.assertIn("Self-check", first)
        self.assertIn("out.doc: ok", first)

    def test_self_check_runs_from_the_write_phase(self):
        # A run that never reaches verify (short local budgets) must still be
        # told what is wrong with the file it just wrote.
        runtime = self.runtime
        checks = {"count": 0}

        async def counting_exec(command, timeout_sec=120):
            if "agentple_check.py" in command:
                checks["count"] += 1
                return {
                    "exit_code": 0,
                    "output": json.dumps({"path": "/filesystem/out.doc", "verdict": "ok"}),
                }
            return {"exit_code": 0, "output": "120 /filesystem/out.doc\n"}

        runtime.session.exec = counting_exec
        note = last_note(self.hook(40.0))  # 60% of a 100 s budget: the write phase
        self.assertIn("[phase write]", note)
        self.assertEqual(checks["count"], 1)
        self.assertIn("Self-check", note)

    def test_survey_phase_is_announced_once(self):
        first = last_note(self.hook(99.0))
        second = last_note(self.hook(98.0))
        self.assertIn("[phase survey]", first)
        self.assertNotIn("[phase survey]", second)

    def test_budget_note_is_still_attached(self):
        note = last_note(self.hook(40.0))
        self.assertIn("[budget]", note)


if __name__ == "__main__":
    unittest.main()
