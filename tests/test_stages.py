"""Run phases: deliverable extraction, phase maths and the filesystem probe."""

from __future__ import annotations

import unittest

from agentcore import config
from agentcore.context import stages
from agentcore.context.stages import StageTracker
from tests.fakes import FakeSession, make_runtime


class ExtractTest(unittest.TestCase):
    def test_finds_named_deliverable_paths(self):
        instruction = (
            "Write the final deliverable to "
            "`/filesystem/dc_structural__eor_revision__blind/output/submission.zip`. "
            "Also update /app/files/job/output/solution.py and read "
            "/app/files/job/input/A-101.png first."
        )
        found = stages.extract_deliverables(instruction)
        self.assertIn("/filesystem/dc_structural__eor_revision__blind/output/submission.zip", found)
        self.assertIn("/app/files/job/output/solution.py", found)
        self.assertNotIn("/app/files/job/input/A-101.png", found)

    def test_rubric_style_instruction_without_files_yields_nothing(self):
        self.assertEqual(stages.extract_deliverables("Write your memo to /filesystem/."), [])

    def test_duplicates_are_collapsed(self):
        text = "Write /a/out/x.docx and again /a/out/x.docx"
        self.assertEqual(stages.extract_deliverables(text), ["/a/out/x.docx"])

    def test_relative_paths_resolve_against_the_workdir(self):
        instruction = (
            "## Expected output\n"
            "One self-contained Python script at `output/solution.py` that builds the model.\n"
        )
        found = stages.extract_deliverables(instruction, "/app/files/job")
        self.assertEqual(found, ["/app/files/job/output/solution.py"])

    def test_input_paths_are_not_deliverables(self):
        instruction = "Write the model from input/A-101.png into output/model.ifc"
        found = stages.extract_deliverables(instruction, "/app/files/job")
        self.assertEqual(found, ["/app/files/job/output/model.ifc"])

    def test_paths_without_a_write_context_are_ignored(self):
        instruction = "The sheets live in project/drawings/A-101.pdf and are reference only."
        self.assertEqual(stages.extract_deliverables(instruction, "/app/files/job"), [])

    def test_templates_and_schemas_are_not_deliverables(self):
        instruction = (
            "Write the package to output/submission.zip following templates/issue_plan.schema.json."
        )
        found = stages.extract_deliverables(
            instruction, "/filesystem/dc_structural__eor_revision__blind"
        )
        self.assertEqual(
            found, ["/filesystem/dc_structural__eor_revision__blind/output/submission.zip"]
        )


class PhaseTest(unittest.TestCase):
    def tracker(self):
        return StageTracker(total_sec=1000.0)

    def test_phase_boundaries(self):
        tracker = self.tracker()
        self.assertEqual(tracker.phase(1000.0, config), "survey")
        self.assertEqual(tracker.phase(800.0, config), "build")
        self.assertEqual(tracker.phase(400.0, config), "write")
        self.assertEqual(tracker.phase(200.0, config), "verify")
        self.assertEqual(tracker.phase(50.0, config), "final")

    def test_unknown_without_a_budget(self):
        self.assertEqual(StageTracker().phase(100.0, config), "unknown")

    def test_each_phase_is_announced_once_but_final_repeats(self):
        tracker = self.tracker()
        self.assertTrue(tracker.should_announce("write"))
        self.assertFalse(tracker.should_announce("write"))
        self.assertTrue(tracker.should_announce("final"))
        self.assertTrue(tracker.should_announce("final"))

    def test_unknown_is_never_announced(self):
        self.assertFalse(self.tracker().should_announce("unknown"))

    def test_probe_only_when_deliverables_are_known(self):
        tracker = self.tracker()
        self.assertFalse(tracker.needs_probe("write"))
        tracker.deliverables = ["/a/out.zip"]
        self.assertTrue(tracker.needs_probe("write"))
        self.assertTrue(tracker.needs_probe("build"))
        self.assertFalse(tracker.needs_probe("survey"))

    def test_each_phase_is_probed_when_first_announced(self):
        tracker = self.tracker()
        tracker.deliverables = ["/a/out.zip"]
        self.assertTrue(tracker.should_probe("build", 30.0, now=100.0))
        self.assertTrue(tracker.should_probe("write", 30.0, now=101.0))
        self.assertTrue(tracker.should_probe("verify", 30.0, now=102.0))

    def test_repeated_final_phase_is_throttled(self):
        tracker = self.tracker()
        tracker.deliverables = ["/a/out.zip"]
        self.assertTrue(tracker.should_probe("final", 30.0, now=100.0))
        self.assertFalse(tracker.should_probe("final", 30.0, now=110.0))
        self.assertTrue(tracker.should_probe("final", 30.0, now=131.0))


class ProbeTest(unittest.TestCase):
    def test_command_quotes_paths(self):
        command = stages.probe_command(["/a/out file.zip"])
        self.assertIn("'/a/out file.zip'", command)
        self.assertIn("wc -c", command)

    def test_empty_command_is_a_noop(self):
        self.assertEqual(stages.probe_command([]), "true")

    def test_parse_reports_written_files_and_sizes(self):
        written, sizes = stages.parse_probe("120 /a/out.zip\n0 /a/memo.docx\n")
        self.assertEqual(written, ["/a/out.zip"])
        self.assertEqual(sizes, {"/a/out.zip": 120, "/a/memo.docx": 0})

    def test_probe_records_what_is_missing(self):
        runtime = make_runtime()
        runtime.stages.deliverables = ["/a/out.zip", "/a/memo.docx"]

        async def fake_exec(command, timeout_sec=120):
            return {"exit_code": 0, "output": "120 /a/out.zip\n"}

        runtime.session.exec = fake_exec
        import asyncio

        asyncio.run(stages.probe(runtime.session, runtime.stages))
        self.assertEqual(runtime.stages.present, ["/a/out.zip"])
        self.assertEqual(runtime.stages.missing, ["/a/memo.docx"])
        self.assertEqual(runtime.stages.probes, 1)

    def test_probe_failure_is_swallowed(self):
        runtime = make_runtime()
        runtime.stages.deliverables = ["/a/out.zip"]

        async def boom(command, timeout_sec=120):
            raise RuntimeError("protocol died")

        runtime.session.exec = boom
        import asyncio

        asyncio.run(stages.probe(runtime.session, runtime.stages))
        self.assertEqual(runtime.stages.probes, 1)
        self.assertEqual(runtime.stages.missing, [])

    def test_unchanged_file_is_reported_after_the_baseline(self):
        runtime = make_runtime()
        runtime.stages.deliverables = ["/a/out.zip"]

        async def fake_exec(command, timeout_sec=120):
            return {"exit_code": 0, "output": "120 /a/out.zip\n"}

        runtime.session.exec = fake_exec
        import asyncio

        asyncio.run(stages.probe(runtime.session, runtime.stages))
        self.assertEqual(runtime.stages.baseline, {"/a/out.zip": 120})
        self.assertEqual(runtime.stages.stale, [])
        asyncio.run(stages.probe(runtime.session, runtime.stages))
        self.assertEqual(runtime.stages.stale, ["/a/out.zip"])

    def test_rewritten_file_is_not_stale(self):
        runtime = make_runtime()
        runtime.stages.deliverables = ["/a/out.zip"]
        sizes = iter(["120 /a/out.zip\n", "999 /a/out.zip\n"])

        async def fake_exec(command, timeout_sec=120):
            return {"exit_code": 0, "output": next(sizes)}

        runtime.session.exec = fake_exec
        import asyncio

        asyncio.run(stages.probe(runtime.session, runtime.stages))
        asyncio.run(stages.probe(runtime.session, runtime.stages))
        self.assertEqual(runtime.stages.stale, [])


class ShrinkTest(unittest.TestCase):
    def test_a_shrunk_deliverable_is_named(self):
        tracker = StageTracker(total_sec=1000.0, deliverables=["/a/model.ifc"])
        tracker.best_sizes = {"/a/model.ifc": 300_000}
        tracker.sizes = {"/a/model.ifc": 1098}
        tracker.shrunk = ["/a/model.ifc"]
        note = stages.build_note("write", 400.0, tracker)
        self.assertIn("SHRANK", note)
        self.assertIn("/a/model.ifc", note)

    def test_a_growing_file_is_not_flagged(self):
        tracker = StageTracker(total_sec=1000.0, deliverables=["/a/model.ifc"])
        tracker.best_sizes = {"/a/model.ifc": 1000}
        tracker.sizes = {"/a/model.ifc": 300_000}
        tracker.shrunk = []
        self.assertNotIn("SHRANK", stages.build_note("write", 400.0, tracker))


class ProbeShrinkTest(unittest.TestCase):
    def test_probe_records_a_shrink_after_a_larger_size(self):
        import asyncio

        runtime = make_runtime()
        runtime.stages.deliverables = ["/a/model.ifc"]
        runtime.stages.best_sizes = {"/a/model.ifc": 300_000}
        sizes = iter(["1098 /a/model.ifc\n"])

        async def fake_exec(command, timeout_sec=120):
            return {"exit_code": 0, "output": next(sizes)}

        runtime.session.exec = fake_exec
        asyncio.run(stages.probe(runtime.session, runtime.stages))
        self.assertEqual(runtime.stages.shrunk, ["/a/model.ifc"])
        self.assertEqual(runtime.stages.best_sizes["/a/model.ifc"], 300_000)


class NoteTest(unittest.TestCase):
    def test_note_names_missing_files(self):
        tracker = StageTracker(total_sec=1000.0, deliverables=["/a/out.zip"])
        tracker.missing = ["/a/out.zip"]
        note = stages.build_note("write", 400.0, tracker)
        self.assertIn("[phase write]", note)
        self.assertIn("6 min left", note)
        self.assertIn("Not on disk yet: /a/out.zip", note)

    def test_note_lists_present_files(self):
        tracker = StageTracker(total_sec=1000.0)
        tracker.present = ["/a/out.zip"]
        self.assertIn("On disk: /a/out.zip", stages.build_note("verify", 200.0, tracker))

    def test_note_warns_about_an_untouched_stub(self):
        tracker = StageTracker(total_sec=1000.0)
        tracker.present = ["/a/out.zip"]
        tracker.stale = ["/a/out.zip"]
        self.assertIn("still the stub", stages.build_note("write", 400.0, tracker))

    def test_verify_note_restates_the_checklist(self):
        tracker = StageTracker(total_sec=1000.0)
        note = stages.build_note(
            "verify", 200.0, tracker, ["State the governing code clause", "Name the responsible party"]
        )
        self.assertIn("Requirements you recorded", note)
        self.assertIn("1. State the governing code clause", note)

    def test_derived_requirements_are_labelled_at_the_write_phase(self):
        tracker = StageTracker(total_sec=1000.0)
        note = stages.build_note(
            "write", 400.0, tracker, ["Tell her plainly whether we can energize"], None, "instruction"
        )
        self.assertIn("NOT exhaustive", note)
        self.assertIn("1. Tell her plainly", note)

    def test_derived_requirements_are_labelled_at_verify(self):
        tracker = StageTracker(total_sec=1000.0)
        note = stages.build_note(
            "verify", 200.0, tracker, ["Tell her plainly whether we can energize"], None, "instruction"
        )
        self.assertIn("Requirements from the task instruction", note)

    def test_missing_checklist_is_demanded(self):
        tracker = StageTracker(total_sec=1000.0)
        note = stages.build_note("write", 400.0, tracker, [], None, "none")
        self.assertIn("call save_checklist with every", note)

    def test_unknown_phase_has_no_note(self):
        self.assertEqual(stages.build_note("unknown", None, StageTracker()), "")


class FakeSessionProbeTest(unittest.TestCase):
    def test_default_fake_session_is_usable(self):
        # Guards the fake itself: an unexpected shape here would hide probe bugs.
        self.assertEqual(FakeSession().time_left(), 3600.0)


if __name__ == "__main__":
    unittest.main()
