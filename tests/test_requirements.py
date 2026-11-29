"""Deriving the requirement list from the instruction text."""

from __future__ import annotations

import unittest

from agentcore.context import requirements

PROSE = (
    "Imogen Strathe of Halbray Community Solar wrote to us on 07/09/2025 asking us to energize "
    "Halbray Field Solar Site 3 from feeder ALN-159 on 07/29/2025 for its pre-PTO backfeed.\n\n"
    "Draft our reply to her as a Word letter, working from the records as they stand at 07/14/2025. "
    "Tell her plainly whether we can energize on 07/29/2025, and give the basis. If anything on the "
    "record stands in the way, say what it is and what has to be done about it before that date and "
    "by whom. Save it as /filesystem/Halbray_Backfeed_Reply.docx.\n\n"
    "Then open one work package for the site listing what Halbray has to settle before the backfeed."
)

BULLETS = """## Deliverables
- A clash-free route for every service
- A reconciliation table of rack counts
- A summary of the assumptions

## Constraints (all checked mechanically)
- Minimum clear height 2600 mm
"""


class ProseTest(unittest.TestCase):
    def test_obligation_sentences_become_requirements(self):
        found = requirements.extract(PROSE)
        joined = " ".join(found)
        self.assertIn("Tell her plainly whether we can energize", joined)
        self.assertIn("what has to be done about it", joined)
        self.assertIn("/filesystem/Halbray_Backfeed_Reply.docx", joined)

    def test_pure_background_is_not_a_requirement(self):
        found = requirements.extract(PROSE)
        self.assertFalse(any(item.startswith("Imogen Strathe") for item in found))

    def test_nothing_is_returned_for_empty_text(self):
        self.assertEqual(requirements.extract(""), [])


class BulletTest(unittest.TestCase):
    def test_bullets_win_over_prose(self):
        found = requirements.extract(BULLETS)
        self.assertEqual(
            found,
            [
                "A clash-free route for every service",
                "A reconciliation table of rack counts",
                "A summary of the assumptions",
                "Minimum clear height 2600 mm",
            ],
        )

    def test_heading_markers_are_stripped(self):
        self.assertFalse(any(item.startswith("#") for item in requirements.extract(BULLETS)))


class StyleTest(unittest.TestCase):
    def test_prose_instruction_is_not_bullet_driven(self):
        self.assertFalse(requirements.uses_bullets(PROSE))

    def test_bullet_instruction_is_recognised(self):
        self.assertTrue(requirements.uses_bullets(BULLETS))

    def test_two_bullets_are_not_enough(self):
        two_bullets = "- one thing here\n- another thing here"
        self.assertFalse(requirements.uses_bullets(two_bullets))


class LimitsTest(unittest.TestCase):
    def test_limit_and_dedupe_are_applied(self):
        text = "\n".join(f"- requirement number {index} with enough words to count" for index in range(30))
        self.assertEqual(len(requirements.extract(text, limit=5)), 5)

        repeated = "- the same requirement line appears twice here\n" * 3
        self.assertEqual(len(requirements.extract(repeated)), 1)

    def test_long_lines_are_truncated(self):
        found = requirements.extract("- " + "word " * 200, limit=1)
        self.assertLessEqual(len(found[0]), requirements.MAX_CHARS)
        self.assertTrue(found[0].endswith("..."))

    def test_short_bullets_are_dropped(self):
        self.assertEqual(requirements.extract("- ok\n- a real requirement with words"), [
            "a real requirement with words"
        ])


if __name__ == "__main__":
    unittest.main()
