"""Evaluate SalesDesk end to end against a fixed set of cases.

Each case is scored two ways:
  1. Deterministic checks: the right tools ran (and the wrong ones did not), the
     expected files exist, the reply quotes the value-model figures exactly,
     and the reply fits the Slack length budget.
  2. An LLM judge (Claude, structured output) grades the reply against a
     case-specific rubric, 1-5.

Usage:
    python evals/run_eval.py                # all cases
    python evals/run_eval.py --case roi-only --no-judge
Results are written to eval_results/<timestamp>.json.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import tempfile
import time
from pathlib import Path

from pydantic import BaseModel

from salesdesk.agent import Agent, AgentResult
from salesdesk.config import Settings
from salesdesk.documents import ValueModelInputs, compute_value_model
from salesdesk.llm import make_backend
from salesdesk.mcp_client import MCPToolProvider

HERE = Path(__file__).parent
MAX_REPLY_WORDS = 200  # prompt asks for 150; allow some slack


class Grade(BaseModel):
    score: int  # 1-5
    reasoning: str


def _money_variants(value: float) -> list[str]:
    """Ways a figure might be written: 1,234,567 / 1.23M / 1.2M / 1234567."""
    v = round(value)
    out = {f"{v:,}", str(v)}
    if abs(v) >= 1_000_000:
        out |= {f"{v / 1e6:.1f}M", f"{v / 1e6:.2f}M"}
    elif abs(v) >= 1_000:
        out |= {f"{v / 1e3:.0f}K", f"{v / 1e3:.0f}k", f"{v / 1e3:.1f}K"}
    return sorted(out)


def deterministic_checks(case: dict, result: AgentResult) -> dict[str, bool]:
    called = [c.name for c in result.tool_calls]
    checks = {
        "finished": result.stop_reason == "end_turn",
        "no_tool_errors": not any(c.is_error for c in result.tool_calls),
        "expected_tools": all(t in called for t in case.get("expect_tools", [])),
        "no_forbidden_tools": not any(t in called for t in case.get("forbid_tools", [])),
        "expected_files": sorted(p.suffix for p in result.files) == sorted(case.get("expect_files", [])),
        "reply_length": len(result.text.split()) <= MAX_REPLY_WORDS,
    }
    if "expect_value_model" in case:
        expected = compute_value_model(ValueModelInputs(**case["expect_value_model"]))
        reply = result.text.replace("$", "")
        roi = f"{expected.roi_percent:g}"
        checks["quotes_roi"] = roi in reply or str(round(expected.roi_percent)) in reply
        checks["quotes_savings"] = any(v in reply for v in _money_variants(expected.annual_gross_savings))
    return checks


async def judge(client, case: dict, result: AgentResult) -> Grade:
    tools_used = ", ".join(c.name for c in result.tool_calls) or "none"
    files = ", ".join(p.name for p in result.files) or "none"
    prompt = (
        "You are grading a Slack sales assistant's reply.\n\n"
        f"<request>\n{case['prompt']}\n</request>\n\n"
        f"<tools_used>{tools_used}</tools_used>\n<files_created>{files}</files_created>\n\n"
        f"<reply>\n{result.text}\n</reply>\n\n"
        f"<rubric>\n{case['rubric']}\n</rubric>\n\n"
        "Score 1-5: 5 fully meets the rubric, 3 partly meets it, 1 fails it or "
        "invents facts. Give one or two sentences of reasoning."
    )
    resp = await client.messages.parse(
        model="claude-opus-5-5",
        max_tokens=2000,
        output_config={"effort": "low"},
        messages=[{"role": "user", "content": prompt}],
        output_format=Grade,
    )
    return resp.parsed_output


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", action="append", help="run only these case ids")
    parser.add_argument("--no-judge", action="store_true", help="skip the LLM judge")
    args = parser.parse_args()

    cases = json.loads((HERE / "cases.json").read_text())
    if args.case:
        cases = [c for c in cases if c["id"] in args.case]

    settings = Settings.from_env()
    judge_client = None
    if not args.no_judge:
        from anthropic import AsyncAnthropic
        judge_client = AsyncAnthropic()

    rows = []
    for case in cases:
        # Fresh output dir per case so file checks only see this case's files.
        out_dir = tempfile.mkdtemp(prefix=f"salesdesk-eval-{case['id']}-")
        os.environ["OUTPUT_DIR"] = out_dir
        async with MCPToolProvider.connect() as tools:
            agent = Agent(make_backend(settings), tools, max_turns=settings.max_agent_turns)
            started = time.perf_counter()
            result, _ = await agent.run(case["prompt"])
            seconds = time.perf_counter() - started
        checks = deterministic_checks(case, result)
        grade = await judge(judge_client, case, result) if judge_client else None
        passed = all(checks.values()) and (grade is None or grade.score >= 4)
        rows.append({
            "id": case["id"], "passed": passed, "checks": checks,
            "judge_score": grade.score if grade else None,
            "judge_reasoning": grade.reasoning if grade else None,
            "tools": [c.name for c in result.tool_calls],
            "files": [p.name for p in result.files],
            "reply": result.text, "seconds": round(seconds, 1),
            "tokens": {"input": result.input_tokens, "output": result.output_tokens},
        })
        failed = [k for k, ok in checks.items() if not ok]
        score = f" judge={grade.score}/5" if grade else ""
        print(f"{'PASS' if passed else 'FAIL'}  {case['id']:<18}{score}  {seconds:5.1f}s"
              + (f"  failed: {', '.join(failed)}" if failed else ""))

    n_pass = sum(r["passed"] for r in rows)
    print(f"\n{n_pass}/{len(rows)} cases passed")
    out = Path("eval_results")
    out.mkdir(exist_ok=True)
    path = out / f"{time.strftime('%Y%m%d-%H%M%S')}.json"
    path.write_text(json.dumps({"model": settings.model, "results": rows}, indent=2))
    print(f"details: {path}")
    return 0 if n_pass == len(rows) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
