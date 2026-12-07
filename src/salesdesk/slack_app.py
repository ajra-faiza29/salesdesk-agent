"""Slack front end: Bolt for Python in Socket Mode.

Mention the bot in a channel, or DM it. Each Slack thread is one conversation;
the agent's files are uploaded back into the thread.
"""

from __future__ import annotations

import asyncio
import logging
import os
from collections import OrderedDict

import aiohttp
from slack_bolt.adapter.socket_mode.async_handler import AsyncSocketModeHandler
from slack_bolt.async_app import AsyncApp

from .agent import Agent
from .config import Settings
from .llm import make_backend
from .mcp_client import MCPToolProvider
from .slack_files import build_user_content, clean_message_text, file_to_text, is_supported

log = logging.getLogger(__name__)

MAX_THREADS = 200  # conversations kept in memory (oldest evicted first)


class ThreadStore:
    """In-memory conversation history per Slack thread, with one lock per thread
    so two quick messages in the same thread do not interleave."""

    def __init__(self, capacity: int = MAX_THREADS):
        self.capacity = capacity
        self._history: OrderedDict[str, list] = OrderedDict()
        self._locks: dict[str, asyncio.Lock] = {}

    def lock(self, key: str) -> asyncio.Lock:
        return self._locks.setdefault(key, asyncio.Lock())

    def get(self, key: str) -> list:
        return self._history.get(key, [])

    def put(self, key: str, messages: list) -> None:
        self._history[key] = messages
        self._history.move_to_end(key)
        while len(self._history) > self.capacity:
            old, _ = self._history.popitem(last=False)
            self._locks.pop(old, None)


async def download_files(files: list[dict], token: str, max_bytes: int) -> tuple[list, list]:
    read, skipped = [], []
    async with aiohttp.ClientSession(headers={"Authorization": f"Bearer {token}"}) as http:
        for f in files:
            name = f.get("name") or "file"
            url = f.get("url_private_download") or f.get("url_private")
            if not url or not is_supported(f) or (f.get("size") or 0) > max_bytes:
                skipped.append(name)
                continue
            async with http.get(url) as resp:
                if resp.status != 200:
                    skipped.append(name)
                    continue
                data = await resp.read()
            read.append((name, file_to_text(name, data)))
    return read, skipped


def build_app(settings: Settings, agent: Agent) -> AsyncApp:
    app = AsyncApp(token=settings.slack_bot_token)
    threads = ThreadStore()

    async def handle(event: dict, say, client) -> None:
        channel = event["channel"]
        thread_ts = event.get("thread_ts") or event["ts"]
        key = f"{channel}:{thread_ts}"
        text = clean_message_text(event.get("text", ""))
        files, skipped = await download_files(
            event.get("files", []), settings.slack_bot_token or "", settings.max_upload_bytes
        )
        content = build_user_content(text, files, skipped)

        await client.reactions_add(channel=channel, timestamp=event["ts"], name="hourglass_flowing_sand")
        try:
            async with threads.lock(key):
                result, history = await agent.run(content, history=threads.get(key))
                threads.put(key, history)
            await say(text=result.text or "Done.", thread_ts=thread_ts)
            for path in result.files:
                await client.files_upload_v2(
                    channel=channel, thread_ts=thread_ts, file=str(path), title=path.name
                )
        except Exception:
            log.exception("agent run failed")
            await say(text="Something went wrong on my side. Please try again.", thread_ts=thread_ts)
        finally:
            await client.reactions_remove(
                channel=channel, timestamp=event["ts"], name="hourglass_flowing_sand"
            )

    @app.event("app_mention")
    async def on_mention(event, say, client):
        await handle(event, say, client)

    @app.event("message")
    async def on_message(event, say, client):
        # Direct messages only; channel messages arrive as app_mention.
        is_dm = event.get("channel_type") == "im"
        from_user = not event.get("bot_id") and event.get("subtype") in (None, "file_share")
        if is_dm and from_user:
            await handle(event, say, client)

    return app


async def run() -> None:
    settings = Settings.from_env()
    if not settings.slack_bot_token or not settings.slack_app_token:
        raise SystemExit("Set SLACK_BOT_TOKEN and SLACK_APP_TOKEN (see .env.example).")
    os.environ.setdefault("OUTPUT_DIR", str(settings.output_dir))
    async with MCPToolProvider.connect() as tools:
        agent = Agent(make_backend(settings), tools, max_turns=settings.max_agent_turns)
        app = build_app(settings, agent)
        log.info("SalesDesk connected with %d MCP tools", len(tools.tool_definitions()))
        await AsyncSocketModeHandler(app, settings.slack_app_token).start_async()


def main() -> None:
    from .telemetry import setup_logging_and_tracing

    setup_logging_and_tracing()
    asyncio.run(run())


if __name__ == "__main__":
    main()
