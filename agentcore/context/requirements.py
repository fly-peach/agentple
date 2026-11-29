"""Pull the deliverable requirements out of the task instruction.

Rubric tasks score the weighted fraction of criteria the deliverable actually
states, so the highest-leverage habit is answering every requirement the
instruction states. Most of those instructions are prose work orders with no
lists at all ("Tell her plainly whether we can energize... and give the basis"),
so the harness derives the requirement list itself instead of hoping the model
writes one: bullets when the instruction has them, obligation sentences when it
does not.

Sibling of codex: `codex-rs/core/src/user_verification` and
`codex-rs/core/src/context/user_goal.rs` (restating what was asked).
"""

from __future__ import annotations

import re

# Sentence openers that carry a deliverable obligation.
_OBLIGATION = re.compile(
    r"\b(tell|give|state|say|include|list|determine|establish|identify|issue|provide|record|"
    r"log|open|return|save|file|draft|write|produce|for each|must|shall|has to|have to|"
    r"needs? to|requires?)\b",
    re.IGNORECASE,
)

# Sentences that open with one of these are the deliverable instructions; a
# sentence that only mentions an obligation mid-way is usually background ("she
# wrote to us asking us to energize ...").
_IMPERATIVE = re.compile(
    r"^(tell|give|state|say|include|list|determine|establish|identify|issue|provide|record|log|"
    r"open|return|save|file|draft|write|produce|calculate|compute|design|verify|check|show|report|"
    r"attach|prepare|build|create|generate|submit|make|use|keep|name|quote|explain|describe|"
    r"for each|then|also|if|when|unless|every|each|settle|work|adopt|address|consider|review|read|"
    r"ensure|confirm|document|define|evaluate|decide|compare|recommend|quote|cite|estimate|size|"
    r"add|note|flag|call out|give me|tell me|two|both|all|the memo|the answer)\b",
    re.IGNORECASE,
)

# A statement of need is a requirement even when it is not an imperative.
_NEED = re.compile(
    r"\b(i need|we need|i want|need to know|needs? to|must|shall|required?|has to|have to)\b",
    re.IGNORECASE,
)

_BULLET = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
_HEADING = re.compile(r"^\s*#{1,6}\s+")
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z(])")
_WHITESPACE = re.compile(r"\s+")

MIN_WORDS = 4
MAX_CHARS = 280


def _clean(text: str) -> str:
    text = _BULLET.sub("", text)
    text = _HEADING.sub("", text)
    text = text.strip().strip("*_` ")
    return _WHITESPACE.sub(" ", text)


def _sentences(text: str) -> list[str]:
    return [part for part in _SENTENCE_SPLIT.split(text) if part and part.strip()]


def _is_requirement(sentence: str) -> bool:
    if len(sentence.split()) < MIN_WORDS:
        return False
    return bool(_OBLIGATION.search(sentence))


def uses_bullets(instruction: str) -> bool:
    """True when the instruction states its requirements as a list.

    A bullet-heavy instruction is a specification (field lists, table columns,
    constraint tables); quoting those lines back as "requirements" is noise. A
    prose instruction is a work order, and its obligation sentences are exactly
    the requirements a rubric judge looks for.
    """
    if not instruction:
        return False
    count = sum(1 for line in instruction.splitlines() if _BULLET.match(line))
    return count >= 3


def extract(instruction: str, limit: int = 16) -> list[str]:
    """Returns the instruction's requirements, most explicit first.

    Bullets and numbered items win when the instruction has them; otherwise
    sentences that state an obligation are used, in document order.

    Args:
      instruction: The task text handed to the harness.
      limit: Maximum number of requirements to return.

    Returns:
      Up to `limit` cleaned, de-duplicated requirement lines.
    """
    if not instruction:
        return []
    lines = instruction.splitlines()

    bullets = [_clean(line) for line in lines if _BULLET.match(line)]
    bullets = [line for line in bullets if len(line.split()) >= 3]
    if bullets:
        chosen = bullets
    else:
        chosen = []
        for line in lines:
            if _HEADING.match(line) or not line.strip():
                continue
            for sentence in _sentences(_clean(line)):
                if not _is_requirement(sentence):
                    continue
                stripped = sentence.strip()
                # Deliverable instructions and statements of need only: a
                # background sentence that merely mentions an obligation
                # ("she wrote to us asking us to energize...") is not one.
                if _IMPERATIVE.match(stripped) or _NEED.search(stripped):
                    chosen.append(stripped)

    out: list[str] = []
    seen: set[str] = set()
    for line in chosen:
        if len(line) > MAX_CHARS:
            line = line[: MAX_CHARS - 3].rstrip() + "..."
        key = line[:80].lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(line)
        if len(out) >= limit:
            break
    return out
