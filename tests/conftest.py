from __future__ import annotations

from types import SimpleNamespace

import pytest


def text_block(text: str):
    return SimpleNamespace(type="text", text=text)


def tool_block(id: str, name: str, input: dict):
    return SimpleNamespace(type="tool_use", id=id, name=name, input=input)


def response(content: list, stop_reason: str):
    return SimpleNamespace(
        content=content,
        stop_reason=stop_reason,
        usage=SimpleNamespace(input_tokens=100, output_tokens=20),
    )


class ScriptedBackend:
    """Stands in for Claude: returns canned responses in order and records requests."""

    model = "fake-model"

    def __init__(self, responses: list):
        self.responses = list(responses)
        self.requests: list[dict] = []

    async def create(self, *, system, messages, tools):
        self.requests.append({"system": system, "messages": list(messages), "tools": tools})
        return self.responses.pop(0)


@pytest.fixture
def out_dir(tmp_path, monkeypatch):
    d = tmp_path / "output"
    monkeypatch.setenv("OUTPUT_DIR", str(d))
    return d
