"""Run the agent from the terminal, without Slack. Handy for demos and debugging.

    salesdesk-cli "Build a 5-slide deck for Northwind Logistics with an ROI case"
"""

from __future__ import annotations

import argparse
import asyncio
import os

from .agent import Agent
from .config import Settings
from .llm import make_backend
from .mcp_client import MCPToolProvider
from .telemetry import setup_logging_and_tracing


async def _run(prompt: str) -> None:
    settings = Settings.from_env()
    os.environ.setdefault("OUTPUT_DIR", str(settings.output_dir))
    async with MCPToolProvider.connect() as tools:
        agent = Agent(make_backend(settings), tools, max_turns=settings.max_agent_turns)
        result, _ = await agent.run(prompt)
    print(result.text)
    for c in result.tool_calls:
        print(f"  tool: {c.name} ({c.seconds:.2f}s){' ERROR' if c.is_error else ''}")
    for f in result.files:
        print(f"  file: {f}")
    print(f"  turns={result.turns} tokens in/out={result.input_tokens}/{result.output_tokens}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run SalesDesk once from the terminal.")
    parser.add_argument("prompt")
    setup_logging_and_tracing()
    asyncio.run(_run(parser.parse_args().prompt))


if __name__ == "__main__":
    main()
