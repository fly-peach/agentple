"""Model factory.

Every sponsored model (and the local token-plan model) is reachable through the
OpenAI-compatible endpoint the evaluator injects via MODEL_BASE_URL /
MODEL_API_KEY (also mirrored as OPENAI_*), so a single code path serves all of
them. `docs/models.md` confirms all eleven google-cloud models support the
OpenAI Chat Completions API for tool calling.
"""

from __future__ import annotations

from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openai import OpenAIProvider

from . import config


def build_model() -> OpenAIChatModel:
    """Build the chat model from the injected environment."""
    if not config.BASE_URL:
        raise RuntimeError(
            "MODEL_BASE_URL is not set; the evaluator injects it for every model"
        )
    provider = OpenAIProvider(
        base_url=config.BASE_URL, api_key=config.API_KEY or "not-needed"
    )
    return OpenAIChatModel(config.MODEL_NAME, provider=provider)