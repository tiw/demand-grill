"""LLM factory — single source of truth for model routing.

Per ADR-002 in ARCHITECTURE.md:
- Interviewer / Critic → high-tier reasoning models (DeepSeek v4 Pro thinking)
- Extractor / Drafter → fast & cheap models (DeepSeek v4 Flash, no thinking)

Providers supported:
- ``deepseek`` (default) — OpenAI-compatible, base_url=https://api.deepseek.com
- ``openai``
- ``anthropic``

Centralizing this lets us swap providers without touching node code.
"""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Literal

from langchain_core.language_models.chat_models import BaseChatModel

Role = Literal["interviewer", "extractor"]

# DeepSeek's OpenAI-compatible endpoint (ref: https://api-docs.deepseek.com/zh-cn/)
DEEPSEEK_BASE_URL = "https://api.deepseek.com"


def _bool_env(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@lru_cache(maxsize=4)
def get_chat_model(role: Role) -> BaseChatModel:
    """Return a configured chat model for the given role.

    Reads provider/model from env so it's swappable per deployment.
    """
    if role == "interviewer":
        provider = os.getenv("INTERVIEWER_PROVIDER", "deepseek").lower()
        model = os.getenv("INTERVIEWER_MODEL", "deepseek-v4-pro")
        # Interviewer needs warmth + reasoning; moderate temperature.
        temperature = 0.4
        # Thinking ON by default for the Interviewer — quality > latency here.
        thinking_default = True
        reasoning_effort_default = os.getenv("INTERVIEWER_REASONING_EFFORT", "medium")
    elif role == "extractor":
        provider = os.getenv("EXTRACTOR_PROVIDER", "deepseek").lower()
        model = os.getenv("EXTRACTOR_MODEL", "deepseek-v4-pro")
        # Extractor must be deterministic; T=0.
        temperature = 0.0
        # Thinking OFF for Extractor — structured output, latency matters.
        thinking_default = False
        reasoning_effort_default = "low"
    else:
        raise ValueError(f"Unknown role: {role}")

    if provider == "deepseek":
        return _build_deepseek(
            role=role,
            model=model,
            temperature=temperature,
            thinking_default=thinking_default,
            reasoning_effort_default=reasoning_effort_default,
        )
    if provider == "openai":
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(model=model, temperature=temperature)
    if provider == "anthropic":
        from langchain_anthropic import ChatAnthropic

        return ChatAnthropic(model=model, temperature=temperature)

    raise ValueError(f"Unsupported provider: {provider}")


def _build_deepseek(
    *,
    role: Role,
    model: str,
    temperature: float,
    thinking_default: bool,
    reasoning_effort_default: str,
) -> BaseChatModel:
    """Wire up DeepSeek through LangChain's OpenAI-compatible client.

    DeepSeek v4 thinking-mode parameters are sent via ``extra_body`` (per
    https://api-docs.deepseek.com/zh-cn/) — non-standard for OpenAI but
    LangChain forwards them through to the SDK.
    """
    from langchain_openai import ChatOpenAI

    api_key = os.getenv("DEEPSEEK_API_KEY")
    if not api_key:
        raise ValueError(
            "DEEPSEEK_API_KEY not set. Either set it in .env, or set "
            f"{role.upper()}_PROVIDER to 'openai' / 'anthropic'."
        )

    base_url = os.getenv("DEEPSEEK_BASE_URL", DEEPSEEK_BASE_URL)

    # Per-role thinking toggle. Override with DEEPSEEK_THINKING_<ROLE>=true|false.
    thinking_env = os.getenv(f"DEEPSEEK_THINKING_{role.upper()}")
    if thinking_env is not None:
        thinking_on = thinking_env.strip().lower() in {"1", "true", "yes", "on"}
    else:
        thinking_on = thinking_default

    extra_body: dict = {
        "thinking": {"type": "enabled" if thinking_on else "disabled"},
    }

    kwargs: dict = {
        "model": model,
        "temperature": temperature,
        "api_key": api_key,
        "base_url": base_url,
        "extra_body": extra_body,
    }

    # reasoning_effort is only meaningful when thinking is enabled.
    if thinking_on:
        kwargs["extra_body"]["reasoning_effort"] = reasoning_effort_default

    return ChatOpenAI(**kwargs)
