"""The record-absence audit trigger and its text."""

from __future__ import annotations

import unittest

from agentcore.context import audit
from agentcore.context.stages import StageTracker

MEMO = (
    "Work from the companion run as it stands, the appropriate test report and certification "
    "document, the amended numbers, and the dimensioned assembly drawing. Our own procedure "
    "governs how the result gets reported."
)

PLAIN = "Route the overhead services from the entries marked on M-101 and write output/solution.py."


class TriggerTest(unittest.TestCase):
    def test_a_procedure_instruction_needs_the_audit(self):
        self.assertTrue(audit.needs_audit(MEMO))

    def test_a_plain_instruction_does_not(self):
        self.assertFalse(audit.needs_audit(PLAIN))

    def test_empty_instruction_does_not(self):
        self.assertFalse(audit.needs_audit(""))


class BlockTest(unittest.TestCase):
    def test_write_phase_asks_for_the_inventory(self):
        text = audit.block("write")
        self.assertIn("present / absent", text)
        self.assertIn("who is entitled to close it", text)

    def test_verify_phase_is_a_reminder(self):
        self.assertIn("record inventory", audit.block("verify"))
        self.assertNotEqual(audit.block("verify"), audit.block("write"))

    def test_other_phases_have_no_audit(self):
        for phase in ("survey", "build", "unknown"):
            self.assertEqual(audit.block(phase), "")


class CadenceTest(unittest.TestCase):
    def test_audit_is_announced_once_per_stage(self):
        tracker = StageTracker(total_sec=1000.0)
        self.assertTrue(tracker.should_audit("write"))
        self.assertFalse(tracker.should_audit("write"))
        self.assertTrue(tracker.should_audit("verify"))
        self.assertFalse(tracker.should_audit("final"))

    def test_other_phases_are_not_audited(self):
        tracker = StageTracker(total_sec=1000.0)
        self.assertFalse(tracker.should_audit("build"))
        self.assertFalse(tracker.should_audit("survey"))

    def test_audit_markers_do_not_collide_with_phase_announcements(self):
        tracker = StageTracker(total_sec=1000.0)
        self.assertTrue(tracker.should_announce("write"))
        self.assertTrue(tracker.should_audit("write"))


if __name__ == "__main__":
    unittest.main()
