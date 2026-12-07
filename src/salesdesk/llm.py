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



class OllamaBackend:
    """Local model adapter for the existing agent protocol."""

    def __init__(self, settings: Settings):
        from ollama import AsyncClient

        self.client = AsyncClient()
        self.model = settings.model

    async def create(self, *, system: str, messages: list, tools: list) -> Any:
        from types import SimpleNamespace
        from uuid import uuid4

        chat = [{"role": "system", "content": system + "\nCall research_company and run_value_model first; wait for their results before creating documents. Use exact user inputs, including implementation_cost and loaded_hourly_cost. Proposal section body must be a string; slide bullets must be a list of strings. Retry rejected calls with corrected arguments. Never claim a file exists unless its tool succeeded."}]
        names = {}
        for msg in messages:
            content = msg["content"]
            if isinstance(content, str):
                chat.append({"role": msg["role"], "content": content})
            elif msg["role"] == "assistant":
                calls, texts = [], []
                for b in content:
                    if b.type == "text":
                        texts.append(b.text)
                    elif b.type == "tool_use":
                        names[b.id] = b.name
                        calls.append({"function": {"name": b.name, "arguments": b.input}})
                entry = {"role": "assistant", "content": "\n".join(texts)}
                if calls:
                    entry["tool_calls"] = calls
                chat.append(entry)
            else:
                for b in content:
                    if b.get("type") == "tool_result":
                        chat.append({"role": "tool", "tool_name": names[b["tool_use_id"]],
                                     "content": ("ERROR: " if b.get("is_error") else "") + b["content"]})
                    elif b.get("type") == "text":
                        chat.append({"role": "user", "content": b["text"]})
        response = await self.client.chat(
            model=self.model, messages=chat, think=True,
            tools=[{"type": "function", "function": {
                "name": t["name"], "description": t["description"],
                "parameters": t["input_schema"]}} for t in tools],
            options={"temperature": 0, "num_ctx": 16384},
        )
        blocks = []
        if response.message.content:
            blocks.append(SimpleNamespace(type="text", text=response.message.content))
        for call in response.message.tool_calls or []:
            blocks.append(SimpleNamespace(type="tool_use", id=uuid4().hex,
                                          name=call.function.name, input=dict(call.function.arguments)))
        return SimpleNamespace(content=blocks,
                               stop_reason="tool_use" if response.message.tool_calls else "end_turn",
                               usage=SimpleNamespace(input_tokens=response.prompt_eval_count or 0,
                                                     output_tokens=response.eval_count or 0))


def make_backend(settings: Settings) -> ModelBackend:
    if settings.llm_backend == "ollama":
        return OllamaBackend(settings)
    if settings.llm_backend == "bedrock":
        return BedrockBackend(settings)
    return AnthropicBackend(settings)
