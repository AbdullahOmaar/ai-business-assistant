"""Provider registry (GEMINI trial, 3A-967).

One code-owned table of the AI providers the assistant + BYOK can
resolve: each provider's OpenAI-shaped chat endpoint, its models
endpoint (the BYOK verify target), and its code-default tier ->
model mapping. D5 (3A-961) shipped ``openai`` only, with the chat
URL, the verify URL and the tier defaults hardcoded in three
places; this registry is now the single source for all three, so a
second provider is a registry entry, not a new code path.

Providers:
- ``openai`` — the platform provider since D5. Its entries mirror
  the pre-registry hardcoded values exactly, and the
  ``model_tier_models`` DB rows (seeded by migration 0027) remain
  the override mechanism for it: a DB row naming ``openai`` wins
  over the registry default, exactly as before.
- ``gemini`` — Google Gemini through its OpenAI-compatible
  endpoint (``/v1beta/openai/``), added for the owner's free-key
  trial (AI Studio free tier). Tier defaults live here in code —
  no DB rows are seeded for gemini, and a DB row naming another
  provider never leaks into a gemini resolution
  (``durable_policies.model_for_provider`` matches the row's
  provider before using it).

Standard tier for gemini is ``gemini-3.1-flash-lite`` — the model
verified live for the registered company key (2026-11-23 +
2026-11-30). Premium was picked by the 3A-967 proof's fallback
chain, with one live call per candidate on the free key:
``gemini-pro-latest`` answered 429 (free-tier quota) and
``gemini-flash-latest`` never answered (120s upstream timeout),
so premium falls back to the verified ``gemini-3.1-flash-lite``
as well; revisit the premium pick when a paid key exists. Older
names (gemini-2.5-flash, gemini-2.0-flash) are closed to this key
("no longer available to new users"), so they are never defaults
here.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ProviderSpec:
    """One provider's endpoints + code-default tier models."""

    name: str
    chat_url: str
    models_url: str
    tier_models: dict[str, str]


PROVIDERS: dict[str, ProviderSpec] = {
    "openai": ProviderSpec(
        name="openai",
        chat_url="https://api.openai.com/v1/chat/completions",
        models_url="https://api.openai.com/v1/models",
        tier_models={"standard": "gpt-4.1-mini", "premium": "gpt-4.1"},
    ),
    "gemini": ProviderSpec(
        name="gemini",
        chat_url="https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
        models_url="https://generativelanguage.googleapis.com/v1beta/openai/models",
        tier_models={
            "standard": "gemini-3.1-flash-lite",
            "premium": "gemini-3.1-flash-lite",
        },
    ),
}


def supported_providers() -> tuple[str, ...]:
    """Provider names in resolution order (openai first — the D5
    priority is preserved wherever a choice exists)."""
    return tuple(PROVIDERS)


def get_provider(name: str) -> ProviderSpec:
    """The spec for one provider. Raises ValueError for an unknown
    name — callers that accept provider names from input validate
    against ``supported_providers()`` first."""
    try:
        return PROVIDERS[name]
    except KeyError:
        raise ValueError(f"unsupported provider '{name}'") from None


def chat_url(name: str) -> str:
    return get_provider(name).chat_url


def models_url(name: str) -> str:
    return get_provider(name).models_url


def default_model(name: str, tier: str) -> str:
    """The code-default model for one provider + tier."""
    spec = get_provider(name)
    try:
        return spec.tier_models[tier]
    except KeyError:
        raise ValueError(
            f"provider '{name}' has no default model for tier '{tier}'"
        ) from None
