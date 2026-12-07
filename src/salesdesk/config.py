"""Runtime settings, read once from the environment."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    llm_backend: str = "anthropic"  # "anthropic" or "bedrock"
    model: str = "claude-opus-5-5"
    effort: str = "medium"
    max_tokens: int = 16000
    max_agent_turns: int = 12
    aws_region: str = "us-east-1"
    output_dir: Path = field(default_factory=lambda: Path("output"))
    slack_bot_token: str | None = None
    slack_app_token: str | None = None
    max_upload_bytes: int = 2_000_000

    @classmethod
    def from_env(cls) -> Settings:
        backend = os.getenv("LLM_BACKEND", "anthropic").lower()
        if backend not in {"anthropic", "bedrock", "ollama"}:
            raise ValueError(f"LLM_BACKEND must be 'anthropic', 'bedrock' or 'ollama', got {backend!r}")
        return cls(
            llm_backend=backend,
            model=os.getenv("OLLAMA_MODEL", "qwen3:8b") if backend == "ollama" else os.getenv("CLAUDE_MODEL", "claude-opus-5-5"),
            effort=os.getenv("CLAUDE_EFFORT", "medium"),
            max_tokens=int(os.getenv("CLAUDE_MAX_TOKENS", "16000")),
            max_agent_turns=int(os.getenv("MAX_AGENT_TURNS", "12")),
            aws_region=os.getenv("AWS_REGION", "us-east-1"),
            output_dir=Path(os.getenv("OUTPUT_DIR", "output")).resolve(),
            slack_bot_token=os.getenv("SLACK_BOT_TOKEN"),
            slack_app_token=os.getenv("SLACK_APP_TOKEN"),
        )
