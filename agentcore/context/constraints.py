"""Numeric-constraint pass: have the agent encode and run the limits it was given.

The checks tasks score `0.4·p + 0.6·G·O'`, and the measured batch showed why they
sit near zero: `hard_pass_rate = 0.0` (every design breaks a hard constraint) and
`mean_p = 0.21`. The harness cannot know the limits — they are in each task's
instruction — but the agent can write them down as a script that measures its own
deliverable and prints PASS/FAIL per constraint. The harness then runs that script
itself at the verify phase, so a failure comes back as a finding instead of
silence.

This is a procedure, not a task answer: it names no task, no limit and no number.
"""

from __future__ import annotations

import re

_UNIT = (
    r"(?:mm|cm|m|km|ft|in|kg|g|t|kn|n|kpa|mpa|pa|psi|%|kw|kwh|kva|a|v|hz|min|s|hr|"
    r"deg|°c|c|mm2|m2|m3|l|gal|lm|cd)"
)
_NUMBER_WITH_UNIT = re.compile(rf"\d+(?:[.,]\d+)?\s*{_UNIT}\b", re.IGNORECASE)
_NUMERIC_COMPARISON = re.compile(r"(?:<=|>=|<|>|≤|≥)\s*\d", re.IGNORECASE)
_OBLIGATION = re.compile(
    r"\b(must|shall|required?|no more than|not exceed|at least|at most|minimum|maximum|"
    r"within|tolerance|limit|hard constraint|clearance|headroom|lowest cost|least cost|"
    r"minimi[sz]e|optimi[sz]e)\b",
    re.IGNORECASE,
)

_WRITE_BLOCK = """[constraints] This answer is graded against numeric limits and an objective. Before you finish:
1. Call `save_selfcheck(script=…)` with a script that reads your deliverable and prints one line per
   limit the instruction states, as `name: measured=… limit=… PASS/FAIL`, exiting non-zero if any FAIL.
   The tool writes `output/.selfcheck.py` and runs it, so you see the failures immediately.
2. Run it, fix every FAIL, and run it again. A design that breaks one hard limit is capped at a fraction of
   the score, however good the rest is.
3. Only once every hard limit passes, improve the objective (cost, length, material, count) while keeping
   every PASS.
The harness runs `output/.selfcheck.py` itself at the verify phase, so a FAIL it prints is a finding you
will see again. Measure with code, never by eye."""

_VERIFY_BLOCK = (
    "[constraints] Before you finish: run your self-check (`save_selfcheck`), make every hard limit PASS, and only "
    "then improve the objective. Report the measured value against each limit in your final message."
)


def needs_constraint_pass(instruction: str, numbers: int = 3, obligations: int = 2) -> bool:
    """Whether the instruction states numeric limits worth checking mechanically."""
    text = instruction or ""
    numeric = len(_NUMBER_WITH_UNIT.findall(text)) + len(_NUMERIC_COMPARISON.findall(text))
    return numeric >= numbers and len(_OBLIGATION.findall(text)) >= obligations


def block(phase: str) -> str:
    """Returns the constraint text for a phase, or an empty string."""
    if phase == "write":
        return _WRITE_BLOCK
    if phase in ("verify", "final"):
        return _VERIFY_BLOCK
    return ""
