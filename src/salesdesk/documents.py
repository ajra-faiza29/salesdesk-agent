"""Pure document-generation and value-model logic. No MCP or Slack here, so it
is easy to unit test. The MCP tool server wraps these functions."""

from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass
from importlib import resources
from pathlib import Path

from docx import Document
from docx.shared import Pt
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from pptx import Presentation
from pptx.util import Pt as PptPt


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "doc"


# ---------------------------------------------------------------- research


def load_companies() -> dict[str, dict]:
    raw = resources.files("salesdesk").joinpath("data/companies.json").read_text()
    return json.loads(raw)


def lookup_company(query: str) -> dict | None:
    """Find a company in the account database by slug or (partial) name."""
    companies = load_companies()
    q = query.strip().lower()
    if _slug(q) in companies:
        return companies[_slug(q)]
    for record in companies.values():
        if q in record["name"].lower() or record["name"].lower() in q:
            return record
    return None


# ------------------------------------------------------------- value model


@dataclass(frozen=True)
class ValueModelInputs:
    users: int
    hours_saved_per_user_per_week: float
    loaded_hourly_cost: float
    adoption_rate: float  # 0..1
    annual_license_cost: float
    implementation_cost: float = 0.0
    years: int = 3

    def validate(self) -> None:
        if self.users <= 0:
            raise ValueError("users must be positive")
        if not 0 < self.adoption_rate <= 1:
            raise ValueError("adoption_rate must be in (0, 1]")
        if self.years < 1 or self.years > 10:
            raise ValueError("years must be between 1 and 10")
        for name in ("hours_saved_per_user_per_week", "loaded_hourly_cost",
                     "annual_license_cost", "implementation_cost"):
            if getattr(self, name) < 0:
                raise ValueError(f"{name} must not be negative")


@dataclass(frozen=True)
class ValueModelResult:
    annual_hours_saved: float
    annual_gross_savings: float
    total_benefit: float
    total_cost: float
    net_benefit: float
    roi_percent: float
    payback_months: float | None


WORK_WEEKS_PER_YEAR = 48


def compute_value_model(inp: ValueModelInputs) -> ValueModelResult:
    inp.validate()
    hours = inp.users * inp.adoption_rate * inp.hours_saved_per_user_per_week * WORK_WEEKS_PER_YEAR
    annual_savings = hours * inp.loaded_hourly_cost
    total_benefit = annual_savings * inp.years
    total_cost = inp.annual_license_cost * inp.years + inp.implementation_cost
    net = total_benefit - total_cost
    roi = (net / total_cost * 100) if total_cost else 0.0
    monthly_net = (annual_savings - inp.annual_license_cost) / 12
    payback = round(inp.implementation_cost / monthly_net, 1) if monthly_net > 0 else None
    if payback is not None and inp.implementation_cost == 0:
        payback = 0.0
    return ValueModelResult(
        annual_hours_saved=round(hours, 1),
        annual_gross_savings=round(annual_savings, 2),
        total_benefit=round(total_benefit, 2),
        total_cost=round(total_cost, 2),
        net_benefit=round(net, 2),
        roi_percent=round(roi, 1),
        payback_months=payback,
    )


def write_value_model_xlsx(company: str, inp: ValueModelInputs, out_dir: Path) -> Path:
    """Write the model as a live Excel workbook: inputs are cells and outputs
    are formulas, so a seller can change an assumption and see ROI update."""
    inp.validate()
    out_dir.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "Value Model"
    bold = Font(bold=True)
    input_fill = PatternFill("solid", fgColor="FFF2CC")

    ws["A1"] = f"Value model: {company}"
    ws["A1"].font = Font(bold=True, size=14)
    ws["A3"], ws["A3"].font = "Inputs", bold
    rows = [
        ("Users", inp.users),
        ("Hours saved per user per week", inp.hours_saved_per_user_per_week),
        ("Loaded hourly cost (USD)", inp.loaded_hourly_cost),
        ("Adoption rate", inp.adoption_rate),
        ("Annual license cost (USD)", inp.annual_license_cost),
        ("Implementation cost (USD)", inp.implementation_cost),
        ("Years", inp.years),
        ("Work weeks per year", WORK_WEEKS_PER_YEAR),
    ]
    for i, (label, value) in enumerate(rows, start=4):
        ws.cell(row=i, column=1, value=label)
        c = ws.cell(row=i, column=2, value=value)
        c.fill = input_fill
    # B4..B11 are inputs
    ws["A13"], ws["A13"].font = "Outputs", bold
    outputs = [
        ("Annual hours saved", "=B4*B7*B5*B11"),
        ("Annual gross savings (USD)", "=B14*B6"),
        ("Total benefit (USD)", "=B15*B10"),
        ("Total cost (USD)", "=B8*B10+B9"),
        ("Net benefit (USD)", "=B16-B17"),
        ("ROI (%)", "=IF(B17=0,0,B18/B17*100)"),
        ("Payback (months)", '=IF((B15-B8)/12<=0,"n/a",B9/((B15-B8)/12))'),
    ]
    for i, (label, formula) in enumerate(outputs, start=14):
        ws.cell(row=i, column=1, value=label)
        ws.cell(row=i, column=2, value=formula).font = bold
    ws.column_dimensions["A"].width = 34
    ws.column_dimensions["B"].width = 18
    path = out_dir / f"{_slug(company)}-value-model.xlsx"
    wb.save(path)
    return path


# ----------------------------------------------------------- Word proposal


def write_proposal_docx(company: str, title: str, sections: list[dict], out_dir: Path) -> Path:
    """sections: [{"heading": str, "body": str, "bullets": [str]}]"""
    if not sections:
        raise ValueError("a proposal needs at least one section")
    out_dir.mkdir(parents=True, exist_ok=True)
    # Managed templates: point DOCX_TEMPLATE at a branded .docx to inherit its styles.
    doc = Document(os.getenv("DOCX_TEMPLATE") or None)
    doc.styles["Normal"].font.name = "Calibri"
    doc.styles["Normal"].font.size = Pt(11)
    doc.add_heading(title, level=0)
    doc.add_paragraph(f"Prepared for {company}").italic = True
    for section in sections:
        doc.add_heading(section.get("heading", "").strip() or "Section", level=1)
        body = section.get("body", "").strip()
        for para in filter(None, (p.strip() for p in body.split("\n\n"))):
            doc.add_paragraph(para)
        for bullet in section.get("bullets", []) or []:
            doc.add_paragraph(str(bullet), style="List Bullet")
    path = out_dir / f"{_slug(company)}-proposal.docx"
    doc.save(path)
    return path


# ------------------------------------------------------- PowerPoint deck


def write_deck_pptx(company: str, title: str, slides: list[dict], out_dir: Path) -> Path:
    """slides: [{"title": str, "bullets": [str], "notes": str}]"""
    if not slides:
        raise ValueError("a deck needs at least one slide")
    out_dir.mkdir(parents=True, exist_ok=True)
    # Managed templates: point PPTX_TEMPLATE at a branded .pptx whose layout 0 is a
    # title slide and layout 1 is title-and-content.
    prs = Presentation(os.getenv("PPTX_TEMPLATE") or None)

    cover = prs.slides.add_slide(prs.slide_layouts[0])
    cover.shapes.title.text = title
    cover.placeholders[1].text = f"Prepared for {company}"

    for spec in slides:
        slide = prs.slides.add_slide(prs.slide_layouts[1])
        slide.shapes.title.text = spec.get("title", "")
        frame = slide.placeholders[1].text_frame
        bullets = spec.get("bullets", []) or []
        for i, bullet in enumerate(bullets):
            para = frame.paragraphs[0] if i == 0 else frame.add_paragraph()
            para.text = str(bullet)
            para.font.size = PptPt(22)
        if spec.get("notes"):
            slide.notes_slide.notes_text_frame.text = spec["notes"]
    path = out_dir / f"{_slug(company)}-deck.pptx"
    prs.save(path)
    return path


def result_dict(result: ValueModelResult) -> dict:
    return asdict(result)
