"""Prompt templates render completely, with no leftover placeholders."""

from __future__ import annotations

import unittest

from agentcore.prompts import instructions


class SystemPromptTest(unittest.TestCase):
    def test_workdir_is_interpolated(self):
        text = instructions.system_prompt("/app/files/job")
        self.assertIn("/app/files/job", text)
        self.assertNotIn("${workdir}", text)

    def test_engineering_discipline_is_included(self):
        text = instructions.system_prompt("/filesystem")
        self.assertIn("Engineering discipline", text)
        self.assertIn("units", text.lower())

    def test_no_template_placeholders_survive(self):
        # budget.md is a template with placeholders by design; the rest are literal.
        for name in ("system.md", "engineering.md", "compaction.md", "summary_prefix.md"):
            with self.subTest(template=name):
                text = instructions.load(name)
                for fragment in ("${workdir}", "${minutes}", "${used}", "${steps}", "${advice}"):
                    if name == "system.md" and fragment == "${workdir}":
                        continue
                    self.assertNotIn(fragment, text)

    def test_budget_template_has_its_placeholders(self):
        text = instructions.load("budget.md")
        for fragment in ("${minutes}", "${used}", "${steps}", "${advice}"):
            self.assertIn(fragment, text)


class BudgetTemplateTest(unittest.TestCase):
    def test_renders_all_fields(self):
        text = instructions.budget_note(minutes="42", used=61, steps=7, advice="Keep going.")
        self.assertIn("42 min left", text)
        self.assertIn("61%", text)
        self.assertIn("step 7", text)


class SummaryTemplateTest(unittest.TestCase):
    def test_summary_is_wrapped_in_the_handoff_prefix(self):
        text = instructions.summary_message("PROGRESS")
        self.assertTrue(text.startswith(instructions.SUMMARY_PREFIX.strip()))
        self.assertTrue(text.endswith("PROGRESS"))


if __name__ == "__main__":
    unittest.main()
