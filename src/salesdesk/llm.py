"""Model backends: the Claude API directly, or Claude on Amazon Bedrock.

Both expose the same Messages API surface, so the agent loop does not care
which one it talks to. Switch with LLM_BACKEND=bedrock.
"""

from __future__ import annotations

from typing import Any, Protocol

from .config import Settings


class ModelBackend(Protocol):
    model: str

    async def create(self, *, system: str, messages: list, tools: list) -> Any: ...


class AnthropicBackend:
    """Claude API. Opts into server-side refusal fallbacks, so a safety decline
    is retried on a fallback model inside the same call."""

    def __init__(self, settings: Settings, client: Any | None = None):
        from anthropic import AsyncAnthropic

        self.client = client or AsyncAnthropic()
        self.model = settings.model
        self.settings = settings

    async def create(self, *, system: str, messages: list, tools: list) -> Any:
        return await self.client.beta.messages.create(
            model=self.model,
            max_tokens=self.settings.max_tokens,
            system=system,
            messages=messages,
            tools=tools,
            thinking={"type": "adaptive"},
            output_config={"effort": self.settings.effort},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )


class BedrockBackend:
    """Claude on Amazon Bedrock through the Messages-API (Mantle) endpoint.
    Uses the standard AWS credential chain (env vars, profile, or task role)."""

    def __init__(self, settings: Settings, client: Any | None = None):
        from anthropic import AsyncAnthropicBedrockMantle

        self.client = client or AsyncAnthropicBedrockMantle(aws_region=settings.aws_region)
        model = settings.model
        self.model = model if model.startswith("anthropic.") else f"anthropic.{model}"
        self.settings = settings

    async def create(self, *, system: str, messages: list, tools: list) -> Any:
        return await self.client.messages.create(
            model=self.model,
            max_tokens=self.settings.max_tokens,
            system=system,
            messages=messages,
            tools=tools,
            thinking={"type": "adaptive"},
            output_config={"effort": self.settings.effort},
        )


def make_backend(settings: Settings) -> ModelBackend:
    if settings.llm_backend == "bedrock":
        return BedrockBackend(settings)
    return AnthropicBackend(settings)
