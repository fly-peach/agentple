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
