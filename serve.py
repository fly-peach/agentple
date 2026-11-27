"""WebSocket harness entry point for the PLE serve protocol.

`taskbridge.run` starts a WebSocket server on 0.0.0.0:$PORT and calls `solve` for
each task connection, sending its return value as the `done` frame.
"""

from __future__ import annotations

import taskbridge

from agentcore.lifecycle import run_agent


async def solve(session: taskbridge.Session) -> str:
    try:
        return await run_agent(session)
    except taskbridge.Cancelled:
        return session.final_message or "Task cancelled."


if __name__ == "__main__":
    taskbridge.run(solve)