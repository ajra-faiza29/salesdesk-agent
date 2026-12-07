"""Turning Slack messages and uploaded files into agent input. Pure functions,
kept separate from the Bolt wiring so they are easy to test."""

from __future__ import annotations

import csv
import io
import re

from openpyxl import load_workbook

TEXT_TYPES = {"text", "csv", "tsv", "markdown", "json", "plain"}
TEXT_EXTENSIONS = (".txt", ".csv", ".tsv", ".md", ".json")
MAX_FILE_CHARS = 30_000

_MENTION = re.compile(r"<@[A-Z0-9]+>")


def clean_message_text(text: str) -> str:
    """Remove bot mentions and surrounding whitespace."""
    return _MENTION.sub("", text or "").strip()


def is_supported(file_info: dict) -> bool:
    name = (file_info.get("name") or "").lower()
    ftype = (file_info.get("filetype") or "").lower()
    return ftype in TEXT_TYPES or ftype == "xlsx" or name.endswith(TEXT_EXTENSIONS + (".xlsx",))


def file_to_text(name: str, data: bytes) -> str:
    """Decode an uploaded file to text the model can read."""
    if name.lower().endswith(".xlsx"):
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        out = io.StringIO()
        writer = csv.writer(out)
        for ws in wb.worksheets:
            out.write(f"# sheet: {ws.title}\n")
            for row in ws.iter_rows(values_only=True):
                if any(v is not None for v in row):
                    writer.writerow(["" if v is None else v for v in row])
        text = out.getvalue()
    else:
        text = data.decode("utf-8", errors="replace")
    if len(text) > MAX_FILE_CHARS:
        text = text[:MAX_FILE_CHARS] + f"\n[... truncated, {len(text) - MAX_FILE_CHARS} more characters]"
    return text


def build_user_content(text: str, files: list[tuple[str, str]], skipped: list[str]) -> str:
    """Combine the message and decoded files into one user turn."""
    parts = [text or "(no message text)"]
    for name, body in files:
        safe_name = name.replace('"', "'")
        parts.append(f'<uploaded_file name="{safe_name}">\n{body}\n</uploaded_file>')
    if skipped:
        parts.append(
            "Note: these attachments could not be read (unsupported type or too large): "
            + ", ".join(skipped)
        )
    return "\n\n".join(parts)
