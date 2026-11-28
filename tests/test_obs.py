"""The structured step log: what a failed run leaves behind."""

from __future__ import annotations

import asyncio
import json
import unittest

from pydantic_ai import BinaryContent, ToolReturn
from pydantic_ai.messages import ToolCallPart

from agentcore import obs
from agentcore.context.compaction import ContextManager
from tests.fakes import FakeSession, make_ctx, make_runtime, png_bytes


class ClipTest(unittest.TestCase):
    def test_short_values_pass_through(self):
        self.assertEqual(obs.clip("abc", 10), "abc")

    def test_long_values_are_truncated_with_a_count(self):
        clipped = obs.clip("x" * 100, 10)
        self.assertTrue(clipped.startswith("x" * 10))
        self.assertIn("90 chars", clipped)

    def test_dicts_are_serialised(self):
        self.assertIn('"command"', obs.clip({"command": "ls"}, 100))


class DescribeResultTest(unittest.TestCase):
    def test_text_result_reports_bytes(self):
        described = obs.describe_result("hello")
        self.assertEqual(described["bytes"], 5)
        self.assertEqual(described["return"], "hello")

    def test_image_tool_return_reports_attachments(self):
        result = ToolReturn(
            return_value="/a.png: image",
            content=[BinaryContent(data=png_bytes(), media_type="image/png")],
        )
        described = obs.describe_result(result)
        self.assertEqual(described["return"], "/a.png: image")
        self.assertEqual(described["attachments"][0]["media"], "image/png")
        self.assertGreater(described["attachments"][0]["bytes"], 0)


class RecordTest(unittest.TestCase):
    def test_record_is_json_with_the_event(self):
        line = obs.record("tool", tool="bash")
        payload = json.loads(line)
        self.assertEqual(payload["event"], "tool")
        self.assertEqual(payload["tool"], "bash")
        self.assertIn("t", payload)

    def test_record_and_send_writes_a_log_frame(self):
        session = FakeSession()
        asyncio.run(obs.record_and_send(session, "phase", phase="write"))
        self.assertEqual(len(session.log_frames), 1)
        self.assertEqual(json.loads(session.log_frames[0])["phase"], "write")

    def test_a_broken_session_never_raises(self):
        class Broken:
            async def log(self, text):
                raise RuntimeError("socket gone")

        asyncio.run(obs.record_and_send(Broken(), "tool", tool="bash"))


class HookTest(unittest.TestCase):
    def setUp(self):
        self.runtime = make_runtime(FakeSession())
        self.ctx = make_ctx(self.runtime)
        self.call = ToolCallPart("bash", {"command": "ls"}, tool_call_id="c1")

    def test_tool_hooks_log_name_args_result_and_duration(self):
        manager = ContextManager()
        asyncio.run(
            manager.before_tool_execute(
                self.ctx, call=self.call, tool_def=None, args={"command": "ls"}
            )
        )
        asyncio.run(
            manager.after_tool_execute(
                self.ctx, call=self.call, tool_def=None, args={"command": "ls"}, result="ok"
            )
        )
        frames = [json.loads(line) for line in self.runtime.session.log_frames]
        tools = [frame for frame in frames if frame["event"] == "tool"]
        self.assertEqual(len(tools), 1)
        self.assertEqual(tools[0]["tool"], "bash")
        self.assertIn("ls", tools[0]["args"])
        self.assertEqual(tools[0]["bytes"], 2)
        self.assertIsNotNone(tools[0]["seconds"])

    def test_tool_without_a_start_still_logs(self):
        asyncio.run(
            ContextManager().after_tool_execute(
                self.ctx, call=self.call, tool_def=None, args={}, result="ok"
            )
        )
        tools = [json.loads(line) for line in self.runtime.session.log_frames]
        self.assertIsNone(tools[0]["seconds"])


if __name__ == "__main__":
    unittest.main()
