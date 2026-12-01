"""Every tool is registered, and each handler works against a fake session."""

from __future__ import annotations

import asyncio
import unittest

from pydantic_ai import ToolReturn

from agentcore.tools import MCP_TOOLS, PLAN_TOOLS, build_tools, tool_names
from agentcore.tools.handlers import (
    checklist,
    selfcheck,
    files,
    patch,
    plan,
    shell,
    summary,
    verify,
    view_image,
    window,
)
from tests.fakes import FakeSession, make_ctx, make_runtime, png_bytes


def run(coroutine):
    """Runs one coroutine, matching the handlers' async signatures."""
    return asyncio.run(coroutine)


class RegistryTest(unittest.TestCase):
    def test_plan_tools_only_without_mcp(self):
        self.assertEqual(tool_names(make_runtime()), list(PLAN_TOOLS))

    def test_mcp_tools_appear_when_the_task_has_servers(self):
        runtime = make_runtime(
            FakeSession(mcp_servers=[{"name": "openproject", "url": "http://localhost:8000"}])
        )
        names = tool_names(runtime)
        self.assertEqual(names, [*PLAN_TOOLS, *MCP_TOOLS])

    def test_every_tool_has_a_description(self):
        for tool in build_tools(make_runtime()):
            self.assertTrue(tool.description, tool.name)


class ShellTest(unittest.TestCase):
    def test_workdir_is_prefixed(self):
        runtime = make_runtime()
        ctx = make_ctx(runtime)
        result = run(shell.bash(ctx, "ls", workdir="/app/files"))
        self.assertIn("cd -- /app/files && ls", runtime.session.commands[0][0])
        self.assertIn("exit_code=0", result)
        self.assertIn("min left", result)

    def test_timeout_is_clamped_to_the_budget(self):
        runtime = make_runtime(FakeSession(time_left=30.0))
        ctx = make_ctx(runtime)
        run(shell.bash(ctx, "sleep 100", timeout_sec=600))
        self.assertLessEqual(runtime.session.commands[0][1], 25)


class FileTest(unittest.TestCase):
    def test_text_round_trip(self):
        runtime = make_runtime(FakeSession(files={"/filesystem/a.txt": b"hello"}))
        ctx = make_ctx(runtime)
        self.assertEqual(run(files.read_file(ctx, "/filesystem/a.txt")), "hello")
        self.assertIn(
            "wrote 5 bytes",
            run(files.write_file(ctx, "/filesystem/b.txt", "world")),
        )
        self.assertIn("edited", run(files.edit_file(ctx, "/filesystem/a.txt", "hello", "bye")))
        self.assertEqual(runtime.session.files["/filesystem/a.txt"], b"bye")

    def test_edit_reports_a_missing_needle(self):
        runtime = make_runtime(FakeSession(files={"/a.txt": b"hello"}))
        result = run(files.edit_file(make_ctx(runtime), "/a.txt", "absent", "x"))
        self.assertTrue(result.startswith("error:"))
        self.assertIn("not found", result)

    def test_read_file_returns_a_picture(self):
        runtime = make_runtime(FakeSession(files={"/a.png": png_bytes()}))
        result = run(files.read_file(make_ctx(runtime), "/a.png"))
        self.assertIsInstance(result, ToolReturn)
        self.assertEqual(len(result.content), 1)
        self.assertTrue(result.content[0].media_type.startswith("image/"))

    def test_read_file_refuses_binary(self):
        runtime = make_runtime(FakeSession(files={"/a.bin": b"\xff\xfe\x00\x01"}))
        result = run(files.read_file(make_ctx(runtime), "/a.bin"))
        self.assertIn("binary", result)


class ViewImageTest(unittest.TestCase):
    def test_crop_shrinks_the_picture(self):
        runtime = make_runtime(FakeSession(files={"/a.png": png_bytes(400, 300)}))
        whole = run(view_image.view_image(make_ctx(runtime), "/a.png"))
        cropped = run(view_image.view_image(make_ctx(runtime), "/a.png", "0.5,0,1,0.5"))
        self.assertIsInstance(cropped, ToolReturn)
        self.assertIn("cropped", cropped.return_value)
        self.assertLess(len(cropped.content[0].data), len(whole.content[0].data))

    def test_bad_crop_is_reported(self):
        runtime = make_runtime(FakeSession(files={"/a.png": png_bytes()}))
        result = run(view_image.view_image(make_ctx(runtime), "/a.png", "0.9,0,0.1,1"))
        self.assertTrue(result.startswith("error:"))


class ApplyPatchToolTest(unittest.TestCase):
    def test_patch_updates_and_adds(self):
        session = FakeSession(files={"/filesystem/a.txt": b"one\ntwo\n"})
        ctx = make_ctx(make_runtime(session))
        text = (
            "*** Begin Patch\n"
            "*** Update File: /filesystem/a.txt\n@@\n one\n-two\n+2\n"
            "*** Add File: /filesystem/b.txt\n+new\n"
            "*** End Patch"
        )
        result = run(patch.apply_patch(ctx, text))
        self.assertIn("patched:", result)
        self.assertEqual(session.files["/filesystem/a.txt"], b"one\n2\n")
        self.assertEqual(session.files["/filesystem/b.txt"], b"new\n")

    def test_patch_deletes(self):
        session = FakeSession(files={"/filesystem/gone.txt": b"x"})
        ctx = make_ctx(make_runtime(session))
        result = run(
            patch.apply_patch(ctx, "*** Begin Patch\n*** Delete File: /filesystem/gone.txt\n*** End Patch")
        )
        self.assertIn("deleted", result)
        self.assertNotIn("/filesystem/gone.txt", session.files)

    def test_bad_patch_returns_an_error(self):
        ctx = make_ctx(make_runtime())
        result = run(patch.apply_patch(ctx, "not a patch"))
        self.assertTrue(result.startswith("error:"))


class PlanTest(unittest.TestCase):
    def test_plan_is_rendered_and_stored(self):
        runtime = make_runtime()
        result = run(
            plan.update_plan(
                make_ctx(runtime),
                [
                    {"step": "read drawings", "status": "completed"},
                    {"step": "build model", "status": "in_progress"},
                ],
            )
        )
        self.assertIn("[x] 1. read drawings", result)
        self.assertIn("[~] 2. build model", result)
        self.assertEqual(len(runtime.plan), 2)

    def test_two_in_progress_steps_are_refused(self):
        runtime = make_runtime()
        result = run(
            plan.update_plan(
                make_ctx(runtime),
                [
                    {"step": "a", "status": "in_progress"},
                    {"step": "b", "status": "in_progress"},
                ],
            )
        )
        self.assertTrue(result.startswith("error:"))
        self.assertEqual(runtime.plan, [])

    def test_unknown_status_is_refused(self):
        result = run(
            plan.update_plan(make_ctx(make_runtime()), [{"step": "a", "status": "done"}])
        )
        self.assertTrue(result.startswith("error:"))


class ChecklistAndVerifyTest(unittest.TestCase):
    def test_checklist_is_stored_and_rendered(self):
        runtime = make_runtime()
        result = run(
            checklist.save_checklist(
                make_ctx(runtime), ["State the governing clause", "Name the party responsible"]
            )
        )
        self.assertIn("checklist saved (2 requirements)", result)
        self.assertIn("1. State the governing clause", result)
        self.assertEqual(len(runtime.checklist), 2)

    def test_empty_checklist_is_refused(self):
        runtime = make_runtime()
        result = run(checklist.save_checklist(make_ctx(runtime), ["  "]))
        self.assertTrue(result.startswith("error:"))
        self.assertEqual(runtime.checklist, [])

    def test_verify_reports_a_failing_script(self):
        import json as jsonlib

        runtime = make_runtime(FakeSession(files={"/out.py": b"print(1)"}))
        commands: list[str] = []

        async def fake_exec(command, timeout_sec=120):
            commands.append(command)
            return {
                "exit_code": 0,
                "output": jsonlib.dumps(
                    {
                        "path": "/out.py",
                        "verdict": "FAILED when run: ModuleNotFoundError: no module named x",
                    }
                ),
            }

        runtime.session.exec = fake_exec
        result = run(verify.verify_deliverable(make_ctx(runtime), ["/out.py"]))
        self.assertIn("FAILED when run", result)
        self.assertIn(verify.SCRIPT_PATH, runtime.session.files)
        self.assertIn("--run", commands[0])

    def test_verify_can_skip_running_the_script(self):
        import json as jsonlib

        runtime = make_runtime(FakeSession(files={"/out.py": b"print(1)"}))
        commands: list[str] = []

        async def fake_exec(command, timeout_sec=120):
            commands.append(command)
            return {"exit_code": 0, "output": jsonlib.dumps({"path": "/out.py", "verdict": "ok"})}

        runtime.session.exec = fake_exec
        run(verify.verify_deliverable(make_ctx(runtime), ["/out.py"], run_python=False))
        self.assertNotIn("--run", commands[0])

    def test_verify_defaults_to_the_instruction_deliverables(self):
        import json as jsonlib

        runtime = make_runtime()
        runtime.stages.deliverables = ["/out.zip"]
        commands: list[str] = []

        async def fake_exec(command, timeout_sec=120):
            commands.append(command)
            return {"exit_code": 0, "output": jsonlib.dumps({"path": "/out.zip", "verdict": "ok"})}

        runtime.session.exec = fake_exec
        run(verify.verify_deliverable(make_ctx(runtime)))
        self.assertIn("/out.zip", commands[0])

    def test_verify_without_paths_is_an_error(self):
        result = run(verify.verify_deliverable(make_ctx(make_runtime())))
        self.assertTrue(result.startswith("error:"))

class SelfCheckToolTest(unittest.TestCase):
    def test_writes_the_script_and_runs_it(self):
        runtime = make_runtime()
        commands: list[str] = []

        async def fake_exec(command, timeout_sec=120):
            commands.append(command)
            return {
                "exit_code": 1,
                "output": "headroom: measured=2400 limit=2600 FAIL\ntrays: measured=14 limit=18 PASS",
            }

        runtime.session.exec = fake_exec
        result = run(selfcheck.save_selfcheck(make_ctx(runtime), "print('x')" * 3))
        self.assertIn("/filesystem/output/.selfcheck.py", runtime.session.files)
        self.assertIn("1 FAIL line", result)
        self.assertIn("headroom", result)
        self.assertIn(".selfcheck.py", commands[0])

    def test_rejects_an_empty_script(self):
        runtime = make_runtime()
        result = run(selfcheck.save_selfcheck(make_ctx(runtime), ""))
        self.assertTrue(result.startswith("error:"))
        self.assertEqual(runtime.session.files, {})

    def test_passing_script_is_reported_as_no_fail_lines(self):
        runtime = make_runtime()

        async def fake_exec(command, timeout_sec=120):
            return {"exit_code": 0, "output": "headroom: measured=2700 limit=2600 PASS"}

        runtime.session.exec = fake_exec
        result = run(selfcheck.save_selfcheck(make_ctx(runtime), "print('ok')" * 4))
        self.assertIn("no FAIL lines", result)

    def test_registry_offers_it(self):
        self.assertIn("save_selfcheck", tool_names(make_runtime()))


class SummaryAndWindowTest(unittest.TestCase):
    def test_summary_sets_the_final_message(self):
        runtime = make_runtime()
        run(summary.set_summary(make_ctx(runtime), "delivered /filesystem/out.txt"))
        self.assertEqual(runtime.session.final_message, "delivered /filesystem/out.txt")

    def test_context_remaining_reports_tokens(self):
        runtime = make_runtime()
        result = run(window.get_context_remaining(make_ctx(runtime)))
        self.assertIn("context tokens remaining", result)

    def test_new_context_window_requests_a_reset(self):
        runtime = make_runtime()
        runtime.session.final_message = "PROGRESS"
        result = run(window.new_context_window(make_ctx(runtime)))
        self.assertIn("new context window", result.lower())
        self.assertTrue(runtime.notes["reset_requested"])
        self.assertEqual(runtime.notes["reset_summary"], "PROGRESS")


if __name__ == "__main__":
    unittest.main()
