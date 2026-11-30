"""The deliverable checker: command shape, parsing, verdicts, installation."""

from __future__ import annotations

import asyncio
import json
import unittest

from agentcore import check
from tests.fakes import FakeSession, make_runtime


def result(path: str, verdict: str = "ok", **extra) -> str:
    return json.dumps({"path": path, "verdict": verdict, **extra})


class CommandTest(unittest.TestCase):
    def test_run_flag_is_added_for_script_checks(self):
        command = check.command(["/a/out.py"], run_python=True, timeout_sec=45)
        self.assertIn("--run", command)
        self.assertIn("AGENTPLE_CHECK_TIMEOUT=45", command)
        self.assertIn(check.SCRIPT_PATH, command)

    def test_paths_are_quoted(self):
        command = check.command(["/a/out file.docx"], run_python=False, timeout_sec=30)
        self.assertIn("'/a/out file.docx'", command)
        self.assertNotIn("--run", command)


class ParseTest(unittest.TestCase):
    def test_parses_one_json_object_per_line(self):
        output = "\n".join([result("/a/one.zip"), result("/a/two.docx", "SUSPECT: too short")])
        results = check.parse(output)
        self.assertEqual(len(results), 2)
        self.assertEqual(results[1]["verdict"], "SUSPECT: too short")

    def test_ignores_noise(self):
        results = check.parse("warning: something\n" + result("/a/one.zip"))
        self.assertEqual(len(results), 1)

    def test_broken_json_is_skipped(self):
        self.assertEqual(check.parse("{not json}"), [])


class VerdictTest(unittest.TestCase):
    def test_failures_exclude_ok(self):
        results = [
            {"path": "/a/one.zip", "verdict": "ok"},
            {"path": "/a/two.py", "verdict": "FAILED when run: boom"},
        ]
        broken = check.failures(results)
        self.assertEqual([item["path"] for item in broken], ["/a/two.py"])

    def test_verdict_lines_use_the_basename_and_stay_short(self):
        lines = check.verdict_lines(
            [{"path": "/a/b/out.py", "verdict": "FAILED when run: " + "x" * 400}]
        )
        self.assertTrue(lines[0].startswith("out.py: FAILED when run:"))
        self.assertLess(len(lines[0]), 330)

    def test_verdict_lines_are_capped(self):
        results = [{"path": f"/a/{index}.zip", "verdict": "ok"} for index in range(10)]
        self.assertEqual(len(check.verdict_lines(results, limit=4)), 4)


class SelfCheckScriptTest(unittest.TestCase):
    def test_candidates_cover_the_workdir_and_each_deliverable_folder(self):
        found = check.selfcheck_candidates("/app/files/job", ["/app/files/job/output/submission.zip"])
        self.assertEqual(found[0], "/app/files/job/.selfcheck.py")
        self.assertIn("/app/files/job/output/.selfcheck.py", found)
        self.assertEqual(len(found), len(set(found)))

    def test_candidates_prefer_output_first_for_the_model(self):
        found = check.selfcheck_candidates("/w", ["/w/output/model.ifc"])
        self.assertIn("/w/output/.selfcheck.py", found)
        self.assertIn("/w/.selfcheck.py", found)

    def test_command_passes_the_scripts_to_the_checker(self):
        command = check.command(
            ["/w/output/model.ifc"], run_python=True, timeout_sec=30,
            selfcheck_paths=["/w/output/.selfcheck.py"],
        )
        self.assertIn("--selfcheck", command)
        self.assertIn("/w/output/.selfcheck.py", command)
        self.assertIn("--run", command)

    def test_command_without_scripts_has_no_flag(self):
        self.assertNotIn("--selfcheck", check.command(["/a.zip"], False, 30))

    def test_run_sends_the_script_flags(self):
        runtime = make_runtime(FakeSession(files={"/w/output/model.ifc": b"x"}))
        commands: list[str] = []

        async def fake_exec(command, timeout_sec=120):
            commands.append(command)
            return {"exit_code": 0, "output": result("/w/output/model.ifc")}

        runtime.session.exec = fake_exec
        results, failure = asyncio.run(
            check.run(
                runtime.session, runtime, ["/w/output/model.ifc"], run_python=False,
                selfcheck_paths=["/w/output/.selfcheck.py"],
            )
        )
        self.assertIsNone(failure)
        self.assertEqual(len(results), 1)
        self.assertIn("--selfcheck", commands[0])

    def test_a_script_verdict_is_rendered_as_pass_or_fail(self):
        lines = check.verdict_lines([
            {
                "kind": "selfcheck-script",
                "path": "/w/output/.selfcheck.py",
                "ok": False,
                "exit_code": 1,
                "tail": "headroom: measured=2400 limit=2600 FAIL",
            }
        ])
        self.assertIn("selfcheck script: FAIL", lines[0])
        self.assertIn("headroom", lines[0])

    def test_a_passing_script_is_rendered_as_pass(self):
        lines = check.verdict_lines([
            {"kind": "selfcheck-script", "path": "/w/.selfcheck.py", "ok": True, "exit_code": 0, "tail": ""}
        ])
        self.assertIn("selfcheck script: PASS", lines[0])

    def test_wrong_arguments_return_before_running_anything(self):
        runtime = make_runtime(FakeSession())
        results, failure = asyncio.run(
            check.run(runtime.session, runtime, [], run_python=False, selfcheck_paths=[])
        )
        self.assertEqual((results, failure), ([], None))

    def test_only_scripts_run_when_no_deliverable_is_named(self):
        runtime = make_runtime(FakeSession(files={"/w/.selfcheck.py": b"print(1)"}))
        commands: list[str] = []

        async def fake_exec(command, timeout_sec=120):
            commands.append(command)
            return {"exit_code": 0, "output": result("/w/.selfcheck.py", kind="selfcheck-script", ok=True)}

        runtime.session.exec = fake_exec
        results, failure = asyncio.run(
            check.run(runtime.session, runtime, [], run_python=False, selfcheck_paths=["/w/.selfcheck.py"])
        )
        self.assertIsNone(failure)
        self.assertIn("--selfcheck", commands[0])


class InstallTest(unittest.TestCase):
    def test_script_is_installed_once(self):
        runtime = make_runtime(FakeSession())
        self.assertIsNone(asyncio.run(check.install(runtime.session, runtime)))
        self.assertIn(check.SCRIPT_PATH, runtime.session.files)
        self.assertTrue(runtime.notes.get("check_installed"))
        before = len(runtime.session.files)
        asyncio.run(check.install(runtime.session, runtime))
        self.assertEqual(len(runtime.session.files), before)


class RunTest(unittest.TestCase):
    def test_run_reports_results_and_the_failure_line(self):
        runtime = make_runtime(FakeSession(files={"/a/out.py": b"print(1)"}))
        commands: list[str] = []

        async def fake_exec(command, timeout_sec=120):
            commands.append(command)
            return {
                "exit_code": 0,
                "output": result("/a/out.py", "FAILED when run: ModuleNotFoundError: x"),
            }

        runtime.session.exec = fake_exec
        results, failure = asyncio.run(
            check.run(runtime.session, runtime, ["/a/out.py"], run_python=True)
        )
        self.assertIsNone(failure)
        self.assertEqual(len(results), 1)
        self.assertIn("FAILED when run", results[0]["verdict"])
        self.assertIn("--run", commands[0])

    def test_run_without_paths_does_nothing(self):
        results, failure = asyncio.run(
            check.run(FakeSession(), make_runtime(), [], run_python=True)
        )
        self.assertEqual((results, failure), ([], None))

    def test_unreadable_output_is_reported(self):
        runtime = make_runtime(FakeSession(files={"/a/out.py": b"x"}))

        async def fake_exec(command, timeout_sec=120):
            return {"exit_code": 0, "output": "no json here"}

        runtime.session.exec = fake_exec
        results, failure = asyncio.run(
            check.run(runtime.session, runtime, ["/a/out.py"], run_python=False)
        )
        self.assertEqual(results, [])
        self.assertIn("no result", failure)


if __name__ == "__main__":
    unittest.main()
