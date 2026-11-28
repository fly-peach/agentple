"""Run phases: survey -> build -> write -> verify -> final.

The benchmark's own task text says to write a complete (if rough) deliverable
early and improve it in place: a run that exhausts its budget with nothing on
disk scores zero, and deliverables on disk before a failure are still graded.
This module turns that into a model-independent schedule: it tracks how much of
the task budget is spent, probes the container for the deliverables the
instruction names, and tells the model what phase it is in and what is missing.

Sibling of codex: `codex-rs/core/src/context/rollout_budget.rs` (budget phases).
"""

from __future__ import annotations

import re
import shlex
from dataclasses import dataclass, field
from typing import Any

# Subtrees that are inputs or noise, never deliverables.
_NOT_DELIVERABLE = ("/input/", "/inputs/", "/tmp/", "/usr/", "/opt/", "/proc/", "/sys/")

# A deliverable is a path the instruction names, with a file extension an
# engineering deliverable actually uses.
DELIVERABLE_SUFFIXES = (
    ".docx",
    ".xlsx",
    ".xlsm",
    ".zip",
    ".ifc",
    ".pdf",
    ".csv",
    ".dxf",
    ".dwg",
    ".py",
    ".md",
    ".txt",
    ".json",
)

_PATH_RE = re.compile(r"(?<![\w/])(/(?:[\w.\-]+/)+[\w.\-]+)")

PHASES = ("survey", "build", "write", "verify", "final")

_DIRECTIVE = {
    "survey": "Survey the inputs before building: read the instruction and the records it names.",
    "build": "Build the answer with code. Keep intermediate results in files, not only in your head.",
    "write": (
        "WRITE PHASE: put a complete but rough version of every deliverable on disk NOW, before any"
        " further exploration. An imperfect file scores partial credit; a missing file scores zero."
    ),
    "verify": (
        "VERIFY PHASE: re-read the instruction's requirements and check the deliverable against each"
        " one. Run verify_deliverable on every path, fix the gaps, and improve what is weakest."
    ),
    "final": (
        "FINAL PHASE: stop exploring. Make sure every deliverable is on disk, call set_summary with"
        " the deliverable paths and the key findings, then answer with a short summary."
    ),
}


def extract_deliverables(instruction: str) -> list[str]:
    """Absolute deliverable paths named by the task instruction.

    Args:
      instruction: The task text handed to the harness.

    Returns:
      Up to twelve paths, in the order the instruction names them.
    """
    found: list[str] = []
    for match in _PATH_RE.finditer(instruction or ""):
        path = match.group(1).rstrip(".,;:)]`'\"")
        if not path.lower().endswith(DELIVERABLE_SUFFIXES):
            continue
        if any(part in path for part in _NOT_DELIVERABLE):
            continue
        if path not in found:
            found.append(path)
    return found[:12]


@dataclass
class StageTracker:
    """Per-run phase state."""

    total_sec: float | None = None
    deliverables: list[str] = field(default_factory=list)
    present: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    announced: list[str] = field(default_factory=list)
    probes: int = 0

    def elapsed_fraction(self, left: float | None) -> float | None:
        """Fraction of the task budget already spent, or None when unknown."""
        if left is None or not self.total_sec or self.total_sec <= 0:
            return None
        remaining = max(0.0, min(float(left), float(self.total_sec)))
        return 1.0 - remaining / float(self.total_sec)

    def phase(self, left: float | None, cfg: Any) -> str:
        """Returns the phase name for the remaining time."""
        elapsed = self.elapsed_fraction(left)
        if elapsed is None:
            return "unknown"
        if elapsed >= cfg.STAGE_FINAL_AT:
            return "final"
        if elapsed >= cfg.STAGE_VERIFY_AT:
            return "verify"
        if elapsed >= cfg.STAGE_WRITE_AT:
            return "write"
        if elapsed >= cfg.STAGE_BUILD_AT:
            return "build"
        return "survey"

    def should_announce(self, phase: str) -> bool:
        """Whether this phase should be announced now.

        Each phase is announced once, except `final`, which repeats on every
        request so the model cannot quietly keep exploring.
        """
        if phase == "unknown":
            return False
        if phase == "final":
            return True
        if phase in self.announced:
            return False
        self.announced.append(phase)
        return True

    def needs_probe(self, phase: str) -> bool:
        """Whether a phase transition should look at the filesystem."""
        return phase in ("write", "verify", "final") and bool(self.deliverables)


def probe_command(paths: list[str]) -> str:
    """Builds the shell one-liner that reports `size path` for existing files."""
    if not paths:
        return "true"
    listed = " ".join(shlex.quote(path) for path in paths)
    return (
        f'for p in {listed}; do if [ -e "$p" ]; then '
        f'printf "%s " "$(wc -c < "$p" 2>/dev/null || echo 0)"; printf "%s\\n" "$p"; fi; done'
    )


def parse_probe(output: str) -> tuple[list[str], list[str]]:
    """Parses `probe_command` output into `(present, empty)` paths.

    A path that exists but is zero bytes counts as not written yet.
    """
    present: list[str] = []
    empty: list[str] = []
    for line in (output or "").splitlines():
        size, _, path = line.strip().partition(" ")
        path = path.strip()
        if not path:
            continue
        try:
            written = int(size) > 0
        except ValueError:
            written = True
        (present if written else empty).append(path)
    return present, empty


async def probe(session: Any, tracker: StageTracker, timeout_sec: int = 30) -> None:
    """Checks which named deliverables are on disk; never raises."""
    if not tracker.deliverables:
        return
    tracker.probes += 1
    try:
        result = await session.exec(probe_command(tracker.deliverables), timeout_sec)
    except Exception:  # noqa: BLE001 - a probe must never break the run
        return
    present, empty = parse_probe(result.get("output") or "")
    tracker.present = present
    tracker.missing = [path for path in tracker.deliverables if path not in present]


def build_note(
    phase: str,
    left: float | None,
    tracker: StageTracker,
    checklist: list[str] | None = None,
) -> str:
    """Renders the phase directive appended to the request."""
    directive = _DIRECTIVE.get(phase, "")
    if not directive:
        return ""
    minutes = "?" if left is None else str(max(0, int(left // 60)))
    lines = [f"[phase {phase}] {minutes} min left. {directive}"]
    if tracker.missing:
        lines.append("Not on disk yet: " + ", ".join(tracker.missing))
    elif tracker.present and phase in ("write", "verify", "final"):
        lines.append("On disk: " + ", ".join(tracker.present))
    if phase == "verify" and tracker.missing:
        lines.append(
            "Write the missing file(s) first, then verify what is already there."
        )
    if phase in ("verify", "final") and checklist:
        lines.append("Requirements you recorded (answer every line):")
        for index, item in enumerate(checklist[:20], start=1):
            lines.append(f"{index}. {item[:200]}")
    return "\n".join(lines)
