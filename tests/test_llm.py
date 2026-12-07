"""Contract test: the real Anthropic SDK client serializes our request correctly.
HTTP is intercepted, so no API key or network is needed."""

import json

import httpx2 as httpx
from anthropic import AsyncAnthropic

from salesdesk.config import Settings
from salesdesk.llm import AnthropicBackend, BedrockBackend

CANNED = {
    "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
    "content": [{"type": "text", "text": "hi"}], "stop_reason": "end_turn",
    "stop_sequence": None, "usage": {"input_tokens": 5, "output_tokens": 1},
}


async def test_anthropic_backend_request_shape():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["beta"] = request.headers.get("anthropic-beta", "")
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=CANNED)

    client = AsyncAnthropic(api_key="test", http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    backend = AnthropicBackend(Settings(), client=client)
    tools = [{"name": "t", "description": "d", "input_schema": {"type": "object", "properties": {}}}]
    resp = await backend.create(system="sys", messages=[{"role": "user", "content": "hello"}], tools=tools)

    assert resp.stop_reason == "end_turn"
    body = seen["body"]
    assert body["model"] == "claude-opus-5-5"
    assert body["thinking"] == {"type": "adaptive"}
    assert body["output_config"] == {"effort": "medium"}
    assert body["fallbacks"] == "default"
    assert "server-side-fallback-2026-07-01" in seen["beta"]
    assert body["tools"][0]["name"] == "t"


def test_bedrock_model_id_prefix():
    backend = BedrockBackend(Settings(llm_backend="bedrock"), client=object())
    assert backend.model == "anthropic.claude-opus-5-5"
