"""Prompt templates and assembly.

Sibling of codex: `codex-rs/prompts` (`templates/` + `src/lib.rs`). Every prompt
lives in `templates/*.md` so wording can be tuned without touching code, and
every placeholder is validated at render time: `string.Template.substitute`
raises instead of silently leaving `$workdir` in the prompt.
"""

from __future__ import annotations

import pathlib
from string import Template

TEMPLATES = pathlib.Path(__file__).with_name("templates")


def load(name: str) -> str:
    """Loads a template by file name."""
    return (TEMPLATES / name).read_text(encoding="utf-8")


def render(template: str, **values: object) -> str:
    """Substitutes `$name` placeholders, raising on anything missing."""
    return Template(template).substitute(**values)


SYSTEM = load("system.md")
ENGINEERING = load("engineering.md")
BUDGET = load("budget.md")
COMPACTION = load("compaction.md")
SUMMARY_PREFIX = load("summary_prefix.md")


def system_prompt(workdir: str) -> str:
    """Returns the full system prompt for one task session."""
    return render(SYSTEM, workdir=workdir).rstrip() + "\n\n" + ENGINEERING.strip() + "\n"


def budget_note(*, minutes: str, used: int, steps: int, advice: str) -> str:
    """Renders the per-request budget line."""
    return render(
        BUDGET, minutes=minutes, used=used, steps=steps, advice=advice
    ).strip()


def summary_message(summary: str) -> str:
    """Wraps a compaction summary in the handoff prefix codex uses."""
    return SUMMARY_PREFIX.strip() + "\n\n" + summary.strip()
