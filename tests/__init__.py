"""Offline tests for the agentple harness.

Everything here runs without network and without Docker: a fake protocol session
stands in for the task container, and `pydantic_ai.models.test.TestModel` stands
in for the model.

Run with `python -m unittest discover -s tests -t .` from the repository root.
"""

from __future__ import annotations
