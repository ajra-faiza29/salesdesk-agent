"""The eval's deterministic grader is itself code, so test it."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "evals"))

from run_eval import deterministic_checks

from salesdesk.agent import AgentResult, ToolCall

CASE = {
    "expect_tools": ["run_value_model"],
    "forbid_tools": ["create_slide_deck"],
    "expect_files": [".xlsx"],
    "expect_value_model": {"users": 120, "hours_saved_per_user_per_week": 3, "loaded_hourly_cost": 48,
                           "adoption_rate": 0.8, "annual_license_cost": 90000},
}


def _result(text, tools, files):
    return AgentResult(text=text, stop_reason="end_turn", turns=2,
                       tool_calls=[ToolCall(t, {}, "", False, 0.1) for t in tools], files=files)


def test_good_reply_passes():
    # 120 * 0.8 * 3 * 48 = 13,824 h * $48 = $663,552/yr; ROI = (1,990,656-270,000)/270,000 = 637.3%
    r = _result("*ROI: 637.3%* with $663,552 in annual savings.", ["run_value_model"], [Path("m.xlsx")])
    assert all(deterministic_checks(CASE, r).values())


def test_wrong_numbers_and_extra_tools_fail():
    r = _result("ROI is about 500%.", ["run_value_model", "create_slide_deck"], [Path("m.xlsx"), Path("d.pptx")])
    checks = deterministic_checks(CASE, r)
    assert not checks["quotes_roi"]
    assert not checks["no_forbidden_tools"]
    assert not checks["expected_files"]
