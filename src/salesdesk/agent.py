"""The agent loop: send the conversation to Claude, run any tools it asks for
through MCP, feed results back, and stop when Claude ends its turn."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from opentelemetry import trace

from .llm import ModelBackend
from .mcp_client import ToolOutcome, ToolProvider
from .prompts import SYSTEM_PROMPT

log = logging.getLogger(__name__)
tracer = trace.get_tracer("salesdesk.agent")

MAX_TOOL_RESULT_CHARS = 20_000


@dataclass
class ToolCall:
    name: str
    input: dict
    output: str
    is_error: bool
    seconds: float


@dataclass
class AgentResult:
    text: str
    stop_reason: str
    turns: int
    tool_calls: list[ToolCall] = field(default_factory=list)
    files: list[Path] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0


def _block_type(block: Any) -> str:
    return block.get("type") if isinstance(block, dict) else getattr(block, "type", "")


def _final_text(content: list) -> str:
    parts = []
    for block in content:
        if _block_type(block) == "text":
            parts.append(block["text"] if isinstance(block, dict) else block.text)
    return "\n".join(p for p in parts if p).strip()


def _requested_artifacts(user_content: str | list) -> dict[str, str]:
    """Identify file formats explicitly requested by the user."""
    if not isinstance(user_content, str):
        return {}
    prompt = user_content.lower()
    requested = {}
    if re.search(r"\b(excel|spreadsheet|xlsx|roi model|value model)\b", prompt):
        requested[".xlsx"] = "run_value_model"
    if re.search(r"\b(word|proposal|docx|document)\b", prompt):
        requested[".docx"] = "create_proposal_document"
    if re.search(r"\b(powerpoint|slides?|deck|pptx|presentation)\b", prompt):
        requested[".pptx"] = "create_slide_deck"
    return requested


def _verified_artifact_reply(result: AgentResult, requested: dict[str, str]) -> str:
    """Report real files and calculations rather than the model's unverified claims."""
    produced = {p.suffix.lower(): p for p in result.files if p.exists()}
    lines = []
    if any(ext in produced for ext in requested):
        lines.append("Verified generated files:")
        lines.extend(f"- {produced[ext].name}" for ext in requested if ext in produced)
    missing = [ext for ext in requested if ext not in produced]
    if missing:
        lines.append("Not generated: " + ", ".join(missing) + ".")
        lines.append("Some requested files could not be completed.")
    roi = next((call for call in reversed(result.tool_calls)
                if call.name == "run_value_model" and not call.is_error), None)
    if roi:
        try:
            data = json.loads(roi.output)
            if isinstance(data, dict):
                data = data.get("result", data)
                if "annual_gross_savings" in data and "roi_percent" in data:
                    years = roi.input.get("years", 3)
                    lines.append(
                        f"Verified ROI model: annual gross savings USD "
                        f"{data['annual_gross_savings']:,.0f}; "
                        f"{years}-year ROI {data['roi_percent']:,.1f}%."
                    )
        except (ValueError, TypeError, KeyError):
            pass
    return "\n".join(lines) if lines else "No requested files were generated."


class Agent:
    def __init__(
        self,
        backend: ModelBackend,
        tools: ToolProvider,
        *,
        system: str = SYSTEM_PROMPT,
        max_turns: int = 12,
    ):
        self.backend = backend
        self.tools = tools
        self.system = system
        self.max_turns = max_turns

    async def run(self, user_content: str | list, history: list | None = None) -> tuple[AgentResult, list]:
        """Run one user request to completion.

        Returns the result and the updated message history. History is only
        ever appended to (never edited), so it can be passed back on the next
        Slack message in the same thread.
        """
        messages = list(history or [])
        messages.append({"role": "user", "content": user_content})
        tool_defs = self.tools.tool_definitions()
        requested_artifacts = _requested_artifacts(user_content)
        completion_reminders = 0
        result = AgentResult(text="", stop_reason="", turns=0)

        with tracer.start_as_current_span("agent.run") as span:
            span.set_attribute("llm.model", self.backend.model)
            while result.turns < self.max_turns:
                result.turns += 1
                with tracer.start_as_current_span("llm.call"):
                    response = await self.backend.create(
                        system=self.system, messages=messages, tools=tool_defs
                    )
                usage = getattr(response, "usage", None)
                if usage is not None:
                    result.input_tokens += getattr(usage, "input_tokens", 0) or 0
                    result.output_tokens += getattr(usage, "output_tokens", 0) or 0

                # Keep every block (thinking, text, tool_use) exactly as returned.
                messages.append({"role": "assistant", "content": response.content})
                stop = response.stop_reason

                if stop == "pause_turn":
                    continue
                if stop != "tool_use":
                    missing = [ext for ext in requested_artifacts
                               if not any(p.suffix.lower() == ext and p.exists()
                                          for p in result.files)]
                    if (stop == "end_turn" and missing and completion_reminders < 2
                            and result.turns < self.max_turns):
                        completion_reminders += 1
                        required_tools = ", ".join(requested_artifacts[ext] for ext in missing)
                        messages.append({
                            "role": "user",
                            "content": (
                                "The requested file types are NOT yet generated: "
                                + ", ".join(missing) + ". "
                                "Call these tools NOW rather than merely describing them: "
                                + required_tools + ". "
                                "Proposal section body values MUST be strings. "
                                "Slide bullets MUST be lists of strings. "
                                "Use only research and exact ROI figures already obtained. "
                                "Do not claim files exist until the tools succeed."
                            ),
                        })
                        continue
                    result.stop_reason = stop
                    result.text = _final_text(response.content)
                    if stop == "refusal":
                        result.text = result.text or "I can't help with that request."
                    elif stop == "max_tokens":
                        result.text = (result.text + "\n\n_(Reply was cut off at the length limit.)_").strip()
                    break

                tool_uses = [b for b in response.content if _block_type(b) == "tool_use"]
                outcomes = await asyncio.gather(*(self._run_tool(b, result) for b in tool_uses))
                # All tool results go back together in one user message.
                messages.append({
                    "role": "user",
                    "content": [
                        {
                            "type": "tool_result",
                            "tool_use_id": block.id,
                            "content": outcome.text[:MAX_TOOL_RESULT_CHARS],
                            **({"is_error": True} if outcome.is_error else {}),
                        }
                        for block, outcome in zip(tool_uses, outcomes, strict=True)
                    ],
                })
            else:
                result.stop_reason = "max_turns"
                result.text = "I hit my step limit before finishing. Try a narrower request."

            if requested_artifacts and result.stop_reason != "refusal":
                result.text = _verified_artifact_reply(result, requested_artifacts)
            span.set_attribute("agent.turns", result.turns)
            span.set_attribute("agent.tool_calls", len(result.tool_calls))
            span.set_attribute("agent.stop_reason", result.stop_reason)
        return result, messages

    async def _run_tool(self, block: Any, result: AgentResult) -> ToolOutcome:
        name, args = block.name, dict(block.input or {})
        started = time.perf_counter()
        with tracer.start_as_current_span("tool.call") as span:
            span.set_attribute("tool.name", name)
            outcome = await self.tools.call(name, args)
            span.set_attribute("tool.is_error", outcome.is_error)
        elapsed = time.perf_counter() - started
        log.info("tool %s (%.2fs, error=%s)", name, elapsed, outcome.is_error)
        result.tool_calls.append(ToolCall(name, args, outcome.text, outcome.is_error, elapsed))
        if outcome.data and not outcome.is_error and outcome.data.get("file_path"):
            path = Path(outcome.data["file_path"])
            if path.exists() and path not in result.files:
                result.files.append(path)
        return outcome


def summarize_tool_calls(result: AgentResult) -> str:
    return json.dumps([{"name": c.name, "input": c.input, "error": c.is_error} for c in result.tool_calls], indent=2)
