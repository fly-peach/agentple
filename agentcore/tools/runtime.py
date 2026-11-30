"""Per-task tool runtime: the deps object every tool handler receives.

One `ToolRuntime` lives for one task session. It owns the protocol session, the
config, the plan and checklist the model maintains, the requirements the harness
derived from the instruction, the deliverable list, the phase tracker, the MCP
manager and the compaction counters, so handlers stay stateless functions.

Sibling of codex: `codex-rs/core/src/tools/context.rs` (`ToolInvocation`) plus
the per-turn state codex keeps on its session.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .. import config as default_config
from ..context.compaction import CompactionState
from ..context.stages import StageTracker


@dataclass
class ToolRuntime:
    """Dependencies shared by every tool handler of one task."""

    session: Any
    cfg: Any = default_config
    instruction: str = ""
    workdir: str = "/"
    plan: list[dict[str, str]] = field(default_factory=list)
    checklist: list[str] = field(default_factory=list)
    suggested_requirements: list[str] = field(default_factory=list)
    requirements_from_bullets: bool = False
    needs_record_audit: bool = False
    needs_constraints: bool = False
    notes: dict[str, Any] = field(default_factory=dict)
    compaction: CompactionState = field(default_factory=CompactionState)
    stages: StageTracker = field(default_factory=StageTracker)
    _mcp: Any = field(default=None, repr=False)

    def remaining(self) -> float | None:
        """Seconds left before the task deadline, or None when unlimited."""
        left = self.session.time_left()
        cap = getattr(self.cfg, "MAX_TASK_SEC", None)
        if left is not None and cap is not None:
            left = min(left, cap)
        return left

    def clamp_timeout(self, seconds: Any) -> int:
        """Clamps a requested command timeout to the remaining budget."""
        try:
            wanted = int(seconds or 120)
        except (TypeError, ValueError):
            wanted = 120
        cap = int(getattr(self.cfg, "BASH_MAX_SEC", 600))
        left = self.remaining()
        if left is not None:
            cap = min(cap, max(1, int(left - 5)))
        return max(1, min(wanted, cap))

    def note(self, text: str) -> str:
        """Appends the minutes-left reminder that codex puts on tool results."""
        left = self.remaining()
        if left is None:
            return text
        return f"{text}\n[{int(left // 60)} min left]"

    def mcp(self) -> Any:
        """Returns the lazily built MCP manager for this session."""
        if self._mcp is None:
            from .handlers.mcp import MCPManager

            self._mcp = MCPManager(self.session)
        return self._mcp
