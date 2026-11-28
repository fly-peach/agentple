"""Context management: budgeting and history compaction.

Split the way codex splits it:

- `estimate`  — cheap token estimates (`codex-rs/core/src/compact_token_budget.rs`)
- `history`   — deterministic trimming (`core/src/context_manager/normalize.rs`)
- `compaction`— the capability that compacts and rewrites history (`core/src/compact.rs`)
- `budget`    — the per-request time/context reminder (`core/src/context/token_budget_context.rs`)
"""

from __future__ import annotations

__all__ = ["budget", "compaction", "estimate", "history"]
