"""History trimming, window boundaries and the budget reminder."""

from __future__ import annotations

import unittest

from pydantic_ai.messages import (
    BinaryContent,
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)

from agentcore.context import budget, history
from agentcore.context.compaction import CompactionState, ContextManager, fresh_history
from tests.fakes import make_runtime, png_bytes


def conversation(turns: int) -> list[object]:
    """Builds a history of `turns` requests, each with a tool call and its return."""
    messages: list[object] = [ModelRequest(parts=[UserPromptPart(content="TASK")])]
    for index in range(turns):
        call_id = f"c{index}"
        messages.append(
            ModelResponse(
                parts=[
                    ToolCallPart("bash", {"command": "ls " + "x" * 200}, tool_call_id=call_id),
                    TextPart(content=f"step {index}"),
                ]
            )
        )
        messages.append(
            ModelRequest(
                parts=[
                    ToolReturnPart(
                        "bash",
                        "exit_code=0\n" + "y" * 4000,
                        tool_call_id=call_id,
                    )
                ]
            )
        )
    return messages


class TrimTest(unittest.TestCase):
    def test_keeps_instruction_and_recent_turns(self):
        messages = conversation(8)
        trimmed, changed = history.trim_history(
            messages, keep_turns=2, tool_chars=100, args_chars=50
        )
        self.assertTrue(changed)
        self.assertIs(trimmed[0], messages[0])
        self.assertEqual(len(trimmed), len(messages))
        old_return = trimmed[2].parts[0].content
        self.assertLess(len(old_return), 4000)
        self.assertIn("clipped from history", old_return)
        # the most recent turn is untouched
        self.assertIs(trimmed[-1], messages[-1])

    def test_short_history_is_unchanged(self):
        messages = conversation(1)
        trimmed, changed = history.trim_history(
            messages, keep_turns=6, tool_chars=100, args_chars=50
        )
        self.assertFalse(changed)
        self.assertEqual(trimmed, messages)

    def test_images_are_replaced_by_text(self):
        messages = [
            ModelRequest(parts=[UserPromptPart(content="TASK")]),
            ModelResponse(
                parts=[ToolCallPart("read_file", {"path": "/a.png"}, tool_call_id="c1")]
            ),
            ModelRequest(
                parts=[
                    ToolReturnPart(
                        "read_file",
                        [BinaryContent(data=png_bytes(), media_type="image/png")],
                        tool_call_id="c1",
                    )
                ]
            ),
            ModelResponse(parts=[TextPart(content="saw it")]),
            ModelRequest(parts=[UserPromptPart(content="next")]),
            ModelResponse(parts=[TextPart(content="done")]),
            ModelRequest(parts=[UserPromptPart(content="more")]),
        ]
        trimmed, _ = history.trim_history(
            messages, keep_turns=1, tool_chars=100, args_chars=50
        )
        rendered = str(trimmed[2].parts[0].content)
        self.assertIn("image omitted", rendered)

    def test_tail_start_walks_back_over_tool_returns(self):
        messages = conversation(4)
        start = history.tail_start(messages, 1)
        # a request carrying tool returns must not be the boundary
        self.assertEqual(messages[start].kind, "response")


class TranscriptTest(unittest.TestCase):
    def test_transcript_names_steps_and_tools(self):
        text = history.transcript(conversation(2), limit=100000)
        self.assertIn("## step", text)
        self.assertIn("[tool bash]", text)
        self.assertIn("[call bash]", text)

    def test_transcript_is_bounded(self):
        text = history.transcript(conversation(6), limit=500)
        self.assertLessEqual(len(text), 600)
        self.assertIn("chars of transcript cut", text)


class BudgetTest(unittest.TestCase):
    def test_final_phase_wording(self):
        text = budget.budget_text(120, 0.4, 5)
        self.assertIn("FINAL PHASE", text)
        self.assertIn("2 min left", text)

    def test_wrap_phase_wording(self):
        self.assertIn("wrapping up", budget.budget_text(20 * 60, 0.4, 5))

    def test_context_warning(self):
        self.assertIn("nearly full", budget.budget_text(3600, 0.9, 5))

    def test_unknown_time_is_rendered(self):
        self.assertIn("? min left", budget.budget_text(None, 0.1, 1))

    def test_attach_budget_reuses_the_last_request(self):
        messages = [ModelRequest(parts=[UserPromptPart(content="TASK")])]
        updated = budget.attach_budget(messages, 1800, 0.2, 3)
        self.assertEqual(len(updated), 1)
        self.assertEqual(len(updated[0].parts), 2)
        self.assertIn("min left", updated[0].parts[-1].content)


class RebuildTest(unittest.TestCase):
    def test_rebuild_keeps_instruction_and_summary(self):
        messages = conversation(6)
        rebuilt = ContextManager._rebuild(messages, "SUMMARY TEXT")
        self.assertIs(rebuilt[0], messages[0])
        self.assertEqual(rebuilt[0].parts[0].content, "TASK")
        joined = "\n".join(
            str(getattr(part, "content", "")) for message in rebuilt for part in message.parts
        )
        self.assertIn("SUMMARY TEXT", joined)

    def test_fresh_history_carries_the_summary(self):
        runtime = make_runtime()
        runtime.notes["reset_requested"] = True
        runtime.notes["reset_summary"] = "PROGRESS"
        fresh = fresh_history(runtime)
        self.assertEqual(len(fresh), 1)
        self.assertIn(runtime.instruction, fresh[0].parts[0].content)
        self.assertIn("PROGRESS", fresh[0].parts[0].content)
        self.assertNotIn("reset_summary", runtime.notes)


class DueTest(unittest.TestCase):
    """The gate that keeps compaction from running when it cannot help."""

    class StubCtx:
        def __init__(self, messages, left=3600.0):
            self.messages = messages
            self._left = left

        def remaining_time(self):
            return self._left

    def test_small_history_is_not_compacted(self):
        ctx = self.StubCtx([ModelRequest(parts=[UserPromptPart(content="TASK")])])
        self.assertFalse(ContextManager()._due(ctx, CompactionState(), 10, 0.99))

    def test_large_history_is_compacted(self):
        ctx = self.StubCtx(conversation(20))
        self.assertTrue(ContextManager()._due(ctx, CompactionState(), 10, 0.99))

    def test_short_on_time_is_not_compacted(self):
        ctx = self.StubCtx(conversation(20), left=60.0)
        self.assertFalse(ContextManager()._due(ctx, CompactionState(), 10, 0.99))

    def test_below_threshold_is_not_compacted(self):
        ctx = self.StubCtx(conversation(20))
        self.assertFalse(ContextManager()._due(ctx, CompactionState(), 10, 0.1))

    def test_two_compactions_too_close_together_are_refused(self):
        state = CompactionState(trims=1, last_step=9)
        ctx = self.StubCtx(conversation(20))
        self.assertFalse(ContextManager()._due(ctx, state, 10, 0.99))


if __name__ == "__main__":
    unittest.main()
