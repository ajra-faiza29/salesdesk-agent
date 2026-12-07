"""MCP tool server. Exposes research, the Excel value model, and Word/PowerPoint
generation as Model Context Protocol tools over stdio.

Built on the official MCP Python SDK's MCPServer (the class formerly called
FastMCP; renamed in mcp 2.x). Run standalone with `salesdesk-tools`, or let the
agent spawn it as a subprocess.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Annotated

from mcp.server.mcpserver import MCPServer
from pydantic import BaseModel, Field

from . import documents as docs

server = MCPServer(
    name="salesdesk-tools",
    instructions="Sales-enablement tools: account research, ROI value model, and document generation.",
)


def _out_dir() -> Path:
    return Path(os.getenv("OUTPUT_DIR", "output")).resolve()


class Section(BaseModel):
    heading: str
    body: str = ""
    bullets: list[str] = Field(default_factory=list)


class Slide(BaseModel):
    title: str
    bullets: list[str] = Field(default_factory=list, max_length=6)
    notes: str = ""


@server.tool()
def research_company(
    company: Annotated[str, Field(description="Company name or slug, e.g. 'Northwind Logistics'")],
) -> dict:
    """Look up an account in the CRM: industry, size, revenue, priorities, tech stack
    and recent news. Always call this before writing anything about a company."""
    record = docs.lookup_company(company)
    if record is None:
        known = ", ".join(r["name"] for r in docs.load_companies().values())
        return {"found": False, "message": f"No CRM record for {company!r}. Known accounts: {known}"}
    return {"found": True, **record}


@server.tool()
def run_value_model(
    company: str,
    users: Annotated[int, Field(gt=0, description="Number of employees who would use the product")],
    hours_saved_per_user_per_week: Annotated[float, Field(ge=0, le=40)],
    loaded_hourly_cost: Annotated[float, Field(ge=0, description="Fully loaded cost per hour, USD")],
    adoption_rate: Annotated[float, Field(gt=0, le=1, description="Share of users who adopt, 0-1")],
    annual_license_cost: Annotated[float, Field(ge=0)],
    implementation_cost: Annotated[float, Field(ge=0)] = 0.0,
    years: Annotated[int, Field(ge=1, le=10)] = 3,
) -> dict:
    """Run the ROI value model and save it as an Excel workbook with live formulas.
    Returns the computed figures; quote these exact numbers, never estimate your own."""
    inputs = docs.ValueModelInputs(
        users=users,
        hours_saved_per_user_per_week=hours_saved_per_user_per_week,
        loaded_hourly_cost=loaded_hourly_cost,
        adoption_rate=adoption_rate,
        annual_license_cost=annual_license_cost,
        implementation_cost=implementation_cost,
        years=years,
    )
    result = docs.compute_value_model(inputs)
    path = docs.write_value_model_xlsx(company, inputs, _out_dir())
    return {"file_path": str(path), **docs.result_dict(result)}


@server.tool()
def create_proposal_document(company: str, title: str, sections: list[Section]) -> dict:
    """Create a Word (.docx) proposal from ordered sections."""
    path = docs.write_proposal_docx(
        company, title, [s.model_dump() for s in sections], _out_dir()
    )
    return {"file_path": str(path), "sections": len(sections)}


@server.tool()
def create_slide_deck(company: str, title: str, slides: list[Slide]) -> dict:
    """Create a PowerPoint (.pptx) deck. A title slide is added automatically.
    Keep it to 4-8 slides with at most 5 short bullets each."""
    path = docs.write_deck_pptx(company, title, [s.model_dump() for s in slides], _out_dir())
    return {"file_path": str(path), "slides": len(slides) + 1}


def main() -> None:
    server.run("stdio")


if __name__ == "__main__":
    main()
