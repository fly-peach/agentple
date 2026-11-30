"""Numeric-constraint pass: trigger, wording, cadence."""

from __future__ import annotations

import unittest

from agentcore.context import constraints
from agentcore.context.stages import StageTracker

CONSTRAINED = (
    "Route the services with 2600 mm minimum headroom, keep 460 mm clear below every sprinkler "
    "deflector, and no two solids may overlap by more than 2 mm. Every service must form one "
    "connected network, and the design must minimise total cable length. The optimum is at "
    "least 12 trays and no more than 18."
)

RHETORICAL = (
    "Draft a letter telling the client whether we can energize on 07/29/2025 and give the basis. "
    "State plainly what stands in the way and what has to be done about it."
)


class TriggerTest(unittest.TestCase):
    def test_numeric_limits_trigger_the_pass(self):
        self.assertTrue(constraints.needs_constraint_pass(CONSTRAINED))

    def test_prose_without_limits_does_not(self):
        self.assertFalse(constraints.needs_constraint_pass(RHETORICAL))

    def test_empty_instruction(self):
        self.assertFalse(constraints.needs_constraint_pass(""))


class BlockTest(unittest.TestCase):
    def test_write_phase_asks_for_a_script_it_can_run(self):
        text = constraints.block("write")
        self.assertIn("output/.selfcheck.py", text)
        self.assertIn("PASS/FAIL", text)

    def test_write_phase_explains_the_cap(self):
        self.assertIn("capped", constraints.block("write"))

    def test_write_phase_puts_compliance_before_the_objective(self):
        text = constraints.block("write")
        self.assertLess(text.index("every hard limit passes"), text.index("improve the objective"))

    def test_verify_phase_is_a_reminder(self):
        self.assertIn("run `output/.selfcheck.py`", constraints.block("verify"))
        self.assertNotEqual(constraints.block("verify"), constraints.block("write"))

    def test_other_phases_are_silent(self):
        for phase in ("survey", "build", "unknown"):
            self.assertEqual(constraints.block(phase), "")


class CadenceTest(unittest.TestCase):
    def test_announced_once_per_stage(self):
        tracker = StageTracker(total_sec=1000.0)
        self.assertTrue(tracker.should_constraints("write"))
        self.assertFalse(tracker.should_constraints("write"))
        self.assertTrue(tracker.should_constraints("verify"))
        self.assertFalse(tracker.should_constraints("final"))

    def test_other_phases_are_not_announced(self):
        tracker = StageTracker(total_sec=1000.0)
        self.assertFalse(tracker.should_constraints("build"))

    def test_markers_do_not_collide_with_audit_or_phase(self):
        tracker = StageTracker(total_sec=1000.0)
        self.assertTrue(tracker.should_announce("write"))
        self.assertTrue(tracker.should_audit("write"))
        self.assertTrue(tracker.should_constraints("write"))


if __name__ == "__main__":
    unittest.main()
