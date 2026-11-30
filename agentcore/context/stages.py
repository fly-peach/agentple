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

import posixpath
import re
import shlex
import time
from dataclasses import dataclass, field
from typing import Any

# Subtrees that are inputs or noise, never deliverables.
_NOT_DELIVERABLE = (
    "/input/",
    "/inputs/",
    "/tmp/",
    "/usr/",
    "/opt/",
    "/proc/",
    "/sys/",
    "/templates/",
    "/template/",
    "/schemas/",
    "/reference/",
)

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

# Paths are often relative to the task's working directory (`output/solution.py`),
# so a match may or may not start at `/`.
_PATH_RE = re.compile(r"(?<![\w/.])(/?[\w.\-]+(?:/[\w.\-]+)+)")

# A sentence that talks about producing something is where deliverables live.
_KEYWORDS = (
    "write",
    "written",
    "submit",
    "deliverable",
    "deliver",
    "save",
    "produce",
    "hand in",
    "issue",
    "create",
    "generate",
)

_SENTENCE_SPLIT = re.compile(r"(?<=[.;:!?])\s+|\n+")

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


def _sentences(text: str) -> list[str]:
    return [part for part in _SENTENCE_SPLIT.split(text or "") if part and part.strip()]


def extract_deliverables(instruction: str, workdir: str = "") -> list[str]:
    """Absolute deliverable paths named by the task instruction.

    A path counts when it sits under an `output/` directory or when its sentence
    talks about writing, submitting or delivering something. Relative paths are
    resolved against `workdir`, which is where the task's shell starts.

    Args:
      instruction: The task text handed to the harness.
      workdir: The task's working directory, for relative paths.

    Returns:
      Up to twelve paths, in the order the instruction names them.
    """
    found: list[str] = []
    for sentence in _sentences(instruction):
        lowered = sentence.lower()
        speaks_of_output = any(keyword in lowered for keyword in _KEYWORDS)
        for match in _PATH_RE.finditer(sentence):
            raw = match.group(1).rstrip(".,;:)]`'\"")
            if not raw.lower().endswith(DELIVERABLE_SUFFIXES):
                continue
            if raw.startswith("/"):
                path = raw
            else:
                if not workdir:
                    continue
                path = posixpath.normpath(posixpath.join(workdir, raw))
            if any(part in path for part in _NOT_DELIVERABLE):
                continue
            if not (speaks_of_output or "/output/" in path):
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
    sizes: dict[str, int] = field(default_factory=dict)
    baseline: dict[str, int] | None = None
    stale: list[str] = field(default_factory=list)
    announced: list[str] = field(default_factory=list)
    probed_phases: list[str] = field(default_factory=list)
    last_probe_at: float = 0.0
    probes: int = 0
    check_lines: list[str] = field(default_factory=list)
    best_sizes: dict[str, int] = field(default_factory=dict)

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
        """Whether a phase transition should look at the filesystem.

        `build` takes the baseline, so later phases can tell a written
        deliverable from the stub the task shipped with it.
        """
        return phase in ("build", "write", "verify", "final") and bool(self.deliverables)

    def should_audit(self, phase: str) -> bool:
        """Whether this phase should ask for the record inventory.

        Announced once at the write phase and once at the verify phase: repeated
        every request it would crowd out the work.
        """
        if phase not in ("write", "verify", "final"):
            return False
        key = "audit:" + ("verify" if phase in ("verify", "final") else "write")
        if key in self.announced:
            return False
        self.announced.append(key)
        return True

    def should_constraints(self, phase: str) -> bool:
        """Whether this phase should carry the numeric-constraint directive."""
        if phase not in ("write", "verify", "final"):
            return False
        key = "constraints:" + ("verify" if phase in ("verify", "final") else "write")
        if key in self.announced:
            return False
        self.announced.append(key)
        return True

    def should_probe(
        self, phase: str, min_sec: float = 30.0, now: float | None = None
    ) -> bool:
        """Whether to probe now.

        Every phase is probed when it is first announced; the repeating final
        phase re-probes at most every `min_sec`, so a run cannot turn into a
        filesystem poll.
        """
        if not self.needs_probe(phase):
            return False
        moment = time.monotonic() if now is None else now
        if phase not in self.probed_phases:
            self.probed_phases.append(phase)
            self.last_probe_at = moment
            return True
        if self.last_probe_at and moment - self.last_probe_at < min_sec:
            return False
        self.last_probe_at = moment
        return True


def probe_command(paths: list[str]) -> str:
    """Builds the shell one-liner that reports `size path` for existing files."""
    if not paths:
        return "true"
    listed = " ".join(shlex.quote(path) for path in paths)
    return (
        f'for p in {listed}; do if [ -e "$p" ]; then '
        f'printf "%s " "$(wc -c < "$p" 2>/dev/null || echo 0)"; printf "%s\\n" "$p"; fi; done'
    )


def parse_probe(output: str) -> tuple[list[str], dict[str, int]]:
    """Parses `probe_command` output into `(written, sizes)`.

    A path that exists but is zero bytes counts as not written yet; it is still
    reported in `sizes` so the baseline can see it.
    """
    written: list[str] = []
    sizes: dict[str, int] = {}
    for line in (output or "").splitlines():
        size, _, path = line.strip().partition(" ")
        path = path.strip()
        if not path:
            continue
        try:
            bytes_written = int(size)
        except ValueError:
            bytes_written = 0
        sizes[path] = bytes_written
        if bytes_written > 0:
            written.append(path)
    return written, sizes


async def probe(session: Any, tracker: StageTracker, timeout_sec: int = 30) -> None:
    """Checks which named deliverables are on disk; never raises."""
    if not tracker.deliverables:
        return
    tracker.probes += 1
    try:
        result = await session.exec(probe_command(tracker.deliverables), timeout_sec)
    except Exception:  # noqa: BLE001 - a probe must never break the run
        return
    present, sizes = parse_probe(result.get("output") or "")
    tracker.present = present
    tracker.sizes = sizes
    tracker.shrunk = [
        path
        for path, size in sizes.items()
        if tracker.best_sizes.get(path, 0) >= 4096 and size < tracker.best_sizes[path] / 2
    ]
    for path, size in sizes.items():
        tracker.best_sizes[path] = max(size, tracker.best_sizes.get(path, 0))
    tracker.missing = [path for path in tracker.deliverables if path not in present]
    if tracker.baseline is None:
        tracker.baseline = dict(sizes)
        tracker.stale = []
        return
    tracker.stale = [
        path
        for path, size in sizes.items()
        if tracker.baseline.get(path) == size and path in present
    ]


def build_note(
    phase: str,
    left: float | None,
    tracker: StageTracker,
    checklist: list[str] | None = None,
    checks: list[str] | None = None,
    checklist_source: str = "recorded",
    audit: str = "",
    constraints: str = "",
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
    if getattr(tracker, "shrunk", None) and phase in ("write", "verify", "final"):
        lines.append(
            "These files SHRANK since you wrote them (did the last write overwrite the real "
            "content with a stub?): " + ", ".join(tracker.shrunk)
        )
    if tracker.stale and phase in ("write", "verify", "final"):
        lines.append(
            "Unchanged since the run started (still the stub the task shipped?): "
            + ", ".join(tracker.stale)
        )
    if phase == "verify" and tracker.missing:
        lines.append(
            "Write the missing file(s) first, then verify what is already there."
        )
    if checks:
        lines.append("Self-check (the harness inspected and, for scripts, ran them):")
        lines.extend(checks)
    if audit:
        lines.append(audit)
    if constraints:
        lines.append(constraints)
    if phase in ("write", "verify", "final"):
        if checklist and checklist_source == "recorded":
            lines.append("Requirements you recorded (answer every line):")
            for index, item in enumerate(checklist[:20], start=1):
                lines.append(f"{index}. {item[:200]}")
        elif checklist:
            label = (
                "These are the requirement lines the harness could extract from the instruction."
                " They are NOT exhaustive: add everything else the instruction asks for with"
                " save_checklist, then write the deliverable:"
                if phase == "write"
                else "Requirements from the task instruction - answer every line somewhere in the"
                " deliverable and in your final message:"
            )
            lines.append(label)
            for index, item in enumerate(checklist[:20], start=1):
                lines.append(f"{index}. {item[:200]}")
        else:
            lines.append(
                "You have not recorded the requirements yet: call save_checklist with every"
                " deliverable requirement in the instruction, then answer each line."
            )
    return "\n".join(lines)
