"""Integration test: spawn the real MCP tool server over stdio and call it."""

from pathlib import Path

from salesdesk.mcp_client import MCPToolProvider


async def test_lists_tools_and_runs_value_model(out_dir):
    async with MCPToolProvider.connect() as tools:
        names = {t["name"] for t in tools.tool_definitions()}
        assert names == {"research_company", "run_value_model", "create_proposal_document", "create_slide_deck"}
        schema = next(t for t in tools.tool_definitions() if t["name"] == "run_value_model")["input_schema"]
        assert "users" in schema["required"]

        out = await tools.call("run_value_model", {
            "company": "Northwind Logistics", "users": 1000, "hours_saved_per_user_per_week": 2,
            "loaded_hourly_cost": 50, "adoption_rate": 0.5, "annual_license_cost": 600000,
            "implementation_cost": 100000,
        })
        assert not out.is_error
        assert out.data["roi_percent"] == 278.9
        assert Path(out.data["file_path"]).exists()


async def test_research_and_documents(out_dir):
    async with MCPToolProvider.connect() as tools:
        found = await tools.call("research_company", {"company": "BrightPath"})
        assert found.data["found"] is True and found.data["employees"] == 900
        missing = await tools.call("research_company", {"company": "Globex"})
        assert missing.data["found"] is False

        deck = await tools.call("create_slide_deck", {
            "company": "BrightPath Retail", "title": "Pilot",
            "slides": [{"title": "Why", "bullets": ["Fast"]}],
        })
        assert Path(deck.data["file_path"]).suffix == ".pptx"
        doc = await tools.call("create_proposal_document", {
            "company": "BrightPath Retail", "title": "Proposal",
            "sections": [{"heading": "Scope", "body": "Pilot in 10 stores."}],
        })
        assert Path(doc.data["file_path"]).suffix == ".docx"


async def test_invalid_arguments_are_errors(out_dir):
    async with MCPToolProvider.connect() as tools:
        out = await tools.call("run_value_model", {"company": "X", "users": -5})
        assert out.is_error
