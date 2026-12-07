from conftest import ScriptedBackend, response, text_block, tool_block

from salesdesk.agent import Agent
from salesdesk.mcp_client import ToolOutcome


class FakeTools:
    def __init__(self, outcomes: dict[str, ToolOutcome]):
        self.outcomes = outcomes
        self.calls = []

    def tool_definitions(self):
        return [{"name": n, "description": "", "input_schema": {"type": "object"}} for n in self.outcomes]

    async def call(self, name, arguments):
        self.calls.append((name, arguments))
        return self.outcomes[name]


async def test_runs_tools_then_answers(tmp_path):
    f = tmp_path / "deck.pptx"
    f.write_bytes(b"x")
    tools = FakeTools({
        "research_company": ToolOutcome('{"found": true}', data={"found": True}),
        "create_slide_deck": ToolOutcome("{}", data={"file_path": str(f)}),
    })
    backend = ScriptedBackend([
        response(
            [text_block("Researching."), tool_block("t1", "research_company", {"company": "Northwind"})],
            "tool_use",
        ),
        response(
            [tool_block("t2", "create_slide_deck", {"company": "Northwind", "title": "x", "slides": []})],
            "tool_use",
        ),
        response([text_block("Here is your deck.")], "end_turn"),
    ])
    result, history = await Agent(backend, tools).run("Make a deck for Northwind")

    assert result.text == "Here is your deck."
    assert result.stop_reason == "end_turn"
    assert result.turns == 3
    assert [c.name for c in result.tool_calls] == ["research_company", "create_slide_deck"]
    assert result.files == [f]
    assert result.input_tokens == 300
    # user, assistant, tool_result, assistant, tool_result, assistant
    assert [m["role"] for m in history] == ["user", "assistant", "user", "assistant", "user", "assistant"]
    assert history[2]["content"][0] == {"type": "tool_result", "tool_use_id": "t1", "content": '{"found": true}'}


async def test_parallel_tool_calls_return_in_one_message():
    tools = FakeTools({"a": ToolOutcome("A"), "b": ToolOutcome("B")})
    backend = ScriptedBackend([
        response([tool_block("1", "a", {}), tool_block("2", "b", {})], "tool_use"),
        response([text_block("ok")], "end_turn"),
    ])
    _, history = await Agent(backend, tools).run("go")
    results = history[2]["content"]
    assert [r["tool_use_id"] for r in results] == ["1", "2"]
    assert [r["content"] for r in results] == ["A", "B"]


async def test_tool_errors_are_reported_to_model():
    tools = FakeTools({"a": ToolOutcome("boom", is_error=True)})
    backend = ScriptedBackend([
        response([tool_block("1", "a", {})], "tool_use"),
        response([text_block("That failed, sorry.")], "end_turn"),
    ])
    result, history = await Agent(backend, tools).run("go")
    assert history[2]["content"][0]["is_error"] is True
    assert result.tool_calls[0].is_error


async def test_stops_at_max_turns():
    tools = FakeTools({"a": ToolOutcome("A")})
    backend = ScriptedBackend([response([tool_block(str(i), "a", {})], "tool_use") for i in range(3)])
    result, _ = await Agent(backend, tools, max_turns=3).run("loop forever")
    assert result.stop_reason == "max_turns"
    assert len(tools.calls) == 3


async def test_refusal_gets_a_safe_reply():
    backend = ScriptedBackend([response([], "refusal")])
    result, _ = await Agent(backend, FakeTools({})).run("bad request")
    assert result.stop_reason == "refusal"
    assert result.text


async def test_history_is_append_only_across_turns():
    backend = ScriptedBackend([response([text_block("one")], "end_turn"), response([text_block("two")], "end_turn")])
    agent = Agent(backend, FakeTools({}))
    _, h1 = await agent.run("first")
    snapshot = list(h1)
    _, h2 = await agent.run("second", history=h1)
    assert h2[: len(snapshot)] == snapshot
    assert len(backend.requests[1]["messages"]) == 3
