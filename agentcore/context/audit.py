"""Record-absence audit: make the model look for what the file server does NOT hold.

On the dev set, the rubric criteria the answer never earns are the negative ones:
"the companion simulation is present only as results output", "no run identifier is
available to cite", "the run record the procedure requires is absent", "no checklist
item is closed, items 2, 3, 4, 5, 7, 9 and 10 remain open". Both a small and a large
model miss all of them, because nothing in a normal writer's flow asks "which record
is missing". This adds that step: when the instruction turns on a governing
procedure, standard or checklist, the harness asks for an inventory of every record
that procedure names, each marked present / absent / present only as output, with
what would close it.

Sibling of codex: `codex-rs/core/src/user_verification` — pointing verification at
what is missing, not only at what was produced. This is a procedure, not a
task answer: it names no task, and it applies to any instruction that references a
governing procedure.
"""

from __future__ import annotations

import re

_TRIGGERS = re.compile(
    r"\b(procedure|procedures|standard|standards|specification|specifications|checklist|"
    r"checklists|protocol|governing|certification|certified|certificate|commissioning|"
    r"test report|record|records|sign-?off|approval|ITP|quality assurance|audit)\b",
    re.IGNORECASE,
)

_WRITE_BLOCK = """[audit] This task turns on records that a governing procedure requires. Before you write:
1. List every record the procedure, standard or checklist names as required: run record, run identifier,
   test report, certification, checklist items, sign-off, approval, calibration record.
2. Mark each one: present / absent / present only as output rather than as a record / present but
   superseded or belonging to another scope.
3. Put that inventory in the deliverable as its own short section, and for each absent or weak item say
   what would close it and who is entitled to close it.
An absence you can prove from the records is a finding the answer is scored on; saying nothing about it
scores nothing."""

_VERIFY_BLOCK = (
    "[audit] Before you finish, confirm the record inventory is in the deliverable: every required "
    "record named present/absent/only-as-output, with what would close the gaps and who can close them."
)


def needs_audit(instruction: str, threshold: int = 2) -> bool:
    """Whether the instruction turns on a governing procedure or record set."""
    return len(_TRIGGERS.findall(instruction or "")) >= threshold


def block(phase: str) -> str:
    """Returns the audit text for a phase, or an empty string."""
    if phase == "write":
        return _WRITE_BLOCK
    if phase in ("verify", "final"):
        return _VERIFY_BLOCK
    return ""
