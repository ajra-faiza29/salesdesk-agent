import pytest
from docx import Document
from openpyxl import load_workbook
from pptx import Presentation

from salesdesk import documents as docs

BASE = dict(
    users=1000,
    hours_saved_per_user_per_week=2,
    loaded_hourly_cost=50,
    adoption_rate=0.5,
    annual_license_cost=600_000,
    implementation_cost=100_000,
    years=3,
)


def test_value_model_math():
    r = docs.compute_value_model(docs.ValueModelInputs(**BASE))
    # 1000 users * 0.5 adoption * 2 h/wk * 48 wk = 48,000 h; * $50 = $2.4M/yr
    assert r.annual_hours_saved == 48_000
    assert r.annual_gross_savings == 2_400_000
    assert r.total_benefit == 7_200_000
    assert r.total_cost == 1_900_000
    assert r.net_benefit == 5_300_000
    assert r.roi_percent == pytest.approx(278.9)
    # $100k / (($2.4M - $0.6M) / 12) = 0.67 months
    assert r.payback_months == pytest.approx(0.7)


def test_value_model_no_payback_when_license_exceeds_savings():
    r = docs.compute_value_model(docs.ValueModelInputs(**{**BASE, "annual_license_cost": 5_000_000}))
    assert r.payback_months is None
    assert r.net_benefit < 0


@pytest.mark.parametrize("field,value", [("users", 0), ("adoption_rate", 1.5), ("years", 0),
                                         ("loaded_hourly_cost", -1)])
def test_value_model_rejects_bad_inputs(field, value):
    with pytest.raises(ValueError):
        docs.compute_value_model(docs.ValueModelInputs(**{**BASE, field: value}))


def test_value_model_xlsx_has_live_formulas(tmp_path):
    path = docs.write_value_model_xlsx("Northwind Logistics", docs.ValueModelInputs(**BASE), tmp_path)
    assert path.name == "northwind-logistics-value-model.xlsx"
    ws = load_workbook(path)["Value Model"]
    assert ws["B4"].value == 1000
    assert ws["B14"].value == "=B4*B7*B5*B11"
    assert str(ws["B19"].value).startswith("=IF(")


def test_proposal_docx(tmp_path):
    path = docs.write_proposal_docx(
        "Acme Health Partners",
        "Admin automation proposal",
        [{"heading": "Why now", "body": "Para one.\n\nPara two.", "bullets": ["a", "b"]}],
        tmp_path,
    )
    d = Document(path)
    texts = [p.text for p in d.paragraphs]
    assert "Admin automation proposal" in texts
    assert "Why now" in texts and "Para two." in texts and "b" in texts


def test_proposal_requires_sections(tmp_path):
    with pytest.raises(ValueError):
        docs.write_proposal_docx("X", "T", [], tmp_path)


def test_deck_pptx(tmp_path):
    path = docs.write_deck_pptx(
        "BrightPath Retail",
        "Weekly store packs",
        [{"title": "Problem", "bullets": ["Too manual", "Too slow"], "notes": "say hi"},
         {"title": "ROI", "bullets": ["278% ROI"]}],
        tmp_path,
    )
    prs = Presentation(path)
    assert len(prs.slides) == 3  # cover + 2
    assert prs.slides[1].shapes.title.text == "Problem"
    assert prs.slides[1].notes_slide.notes_text_frame.text == "say hi"


def test_lookup_company_by_name_and_slug():
    assert docs.lookup_company("northwind logistics")["employees"] == 4200
    assert docs.lookup_company("Acme Health")["industry"] == "Healthcare services"
    assert docs.lookup_company("no such co") is None
