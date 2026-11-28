"""Model factory.

Every sponsored model (and the local token-plan model) is reached through the
OpenAI-compatible endpoint the evaluator injects via MODEL_BASE_URL /
MODEL_API_KEY (also mirrored as OPENAI_*), so a single code path serves all of
them. The profile is merged with the provider default and enables image input,
so the multimodal `view_image` tool works for models whose name has no built-in
profile (e.g. a local token-plan model).
"""

from __future__ import annotations

from typing import Any

from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openai import OpenAIProvider

from . import config

# What `view_image` can send after preparation (see agentcore/imaging.py).
_IMAGE_TYPES = frozenset({"image/png", "image/jpeg"})


def build_model() -> OpenAIChatModel:
    """Builds the chat model from the injected environment."""
    if not config.BASE_URL:
        raise RuntimeError(
            "MODEL_BASE_URL is not set; the evaluator injects it for every model"
        )
    provider = OpenAIProvider(
        base_url=config.BASE_URL, api_key=config.API_KEY or "not-needed"
    )
    profile: dict[str, Any] = {
        "supports_image_input": True,
        "supported_image_media_types": _IMAGE_TYPES,
    }
    if config.CONTEXT_WINDOW > 0:
        profile["context_window"] = config.CONTEXT_WINDOW
    return OpenAIChatModel(config.MODEL_NAME, provider=provider, profile=profile)