"""A pydantic-ai agent harness for Physical-Engineering's Last Exam.

Layers, mirroring `codex-rs/core`:

- `lifecycle`  — runs one task session under the deadline (codex: `session`)
- `provider`   — model factory (codex: `model-provider`)
- `tools`      — the model-facing tool surface (codex: `core/src/tools`)
- `context`    — budgeting and history compaction (codex: `compact.rs`, `context/`)
- `prompts`    — system prompt templates (codex: `prompts/`)
- `usage`      — token accounting over the protocol `usage` frame
"""

from __future__ import annotations

__all__ = [
    "config",
    "context",
    "imaging",
    "lifecycle",
    "prompts",
    "provider",
    "tools",
    "truncation",
    "usage",
]
