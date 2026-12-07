"""Regression tests: the model may falsely claim files were attached."""

from conftest import ScriptedBackend, response, text_block, tool_block

from salesdesk.agent import Agent
from salesdesk.mcp_client import ToolOutcome


class ArtifactTools:
    def __init__(self, file_path):
        self.file_path = file_path
        self.calls = []

    def tool_definitions(self):
        return [{"name": "create_proposal_document", "description": "",
                 "input_schema": {"type": "object"}}]

    async def call(self, name, arguments):
        self.calls.append(name)
        return ToolOutcome('{"file_path": "' + str(self.file_path) + '"}',
                           data={"file_path": str(self.file_path)})


async def test_missing_artifact_forces_real_tool_call(tmp_path):
    path = tmp_path / "example-proposal.docx"
    path.write_bytes(b"docx-for-test")
    tools = ArtifactTools(path)
    model = ScriptedBackend([
        response([text_block("Proposal attached!")], "end_turn"),
        response([tool_block("t1", "create_proposal_document",
                             {"company": "Example", "title": "Proposal",
                              "sections": [{"heading": "Summary", "body": "Hello"}]})],
                 "tool_use"),
        response([text_block("Attached proposal.docx")], "end_turn"),
    ])
    result, history = await Agent(model, tools).run("Generate a Word proposal for Example")
    assert result.turns == 3
    assert tools.calls == ["create_proposal_document"]
    assert result.files == [path]
    assert "example-proposal.docx" in result.text
    assert "Verified generated files" in result.text
    assert "NOT yet generated" in history[2]["content"]


async def test_never_claims_uncreated_files(tmp_path):
    tools = ArtifactTools(tmp_path / "never-created.docx")
    model = ScriptedBackend([
        response([text_block("Attached everything!")], "end_turn"),
        response([text_block("I fixed it, files attached!")], "end_turn"),
        response([text_block("Success, trust me!")], "end_turn"),
    ])
    result, _ = await Agent(model, tools).run("Generate a Word proposal")
    assert result.turns == 3
    assert not result.files
    assert ".docx" in result.text
    assert "Not generated" in result.text
    assert "Attached" not in result.text
