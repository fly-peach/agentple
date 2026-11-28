"""Model factory.

Every sponsored model (and the local token-plan model) is reached through the
OpenAI-compatible endpoint the evaluator injects via `MODEL_BASE_URL` /
`MODEL_API_KEY` (also mirrored as `OPENAI_*`), so one code path serves all of
them. The profile is merged with the provider default and enables image input,
so the multimodal image tools work for models that have no built-in profile
(the local token-plan model, for one).

The HTTP client is built here (on `httpx2`, the client pydantic-ai uses from 2.7x
on) with explicit timeouts. A model endpoint that
stops sending bytes mid-response would otherwise hold a run open for the SDK's
default ten minutes with no way to notice; with these, the attempt fails, the
error is a connection error, and `RetryOnModelErrors` retries it.

Sibling of codex: `codex-rs/model-provider` (provider selection),
`codex-rs/model-provider-info` (capability profiles) and
`codex-rs/core/src/responses_retry.rs` (the retry policy these timeouts feed).
"""

from __future__ import annotations

from typing import Any

import httpx2
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openai import OpenAIProvider

from . import config

# What the image tools can send after preparation (see agentcore/imaging.py).
_IMAGE_TYPES = frozenset({"image/png", "image/jpeg"})


def http_timeout() -> httpx2.Timeout:
    """Timeouts for one model request attempt.

    The read timeout is the one that matters: an endpoint that accepts a request
    and then sends nothing for this long is treated as a failed attempt.
    """
    return httpx2.Timeout(
        connect=config.MODEL_CONNECT_TIMEOUT,
        read=config.REQUEST_TIMEOUT,
        write=config.MODEL_WRITE_TIMEOUT,
        pool=config.MODEL_CONNECT_TIMEOUT,
    )


def build_model() -> OpenAIChatModel:
    """Builds the chat model from the injected environment."""
    if not config.BASE_URL:
        raise RuntimeError(
            "MODEL_BASE_URL is not set; the evaluator injects it for every model"
        )
    provider = OpenAIProvider(
        base_url=config.BASE_URL,
        api_key=config.API_KEY or "not-needed",
        http_client=httpx2.AsyncClient(timeout=http_timeout()),
    )
    profile: dict[str, Any] = {
        "supports_image_input": True,
        "supported_image_media_types": _IMAGE_TYPES,
    }
    if config.CONTEXT_WINDOW > 0:
        profile["context_window"] = config.CONTEXT_WINDOW
    return OpenAIChatModel(config.MODEL_NAME, provider=provider, profile=profile)
