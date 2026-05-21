"""Format customer/contact notes as readable HTML."""
from __future__ import annotations

import html
import re
from urllib.parse import urlparse

_URL_RE = re.compile(r"https?://[^\s<>'\"]+", re.I)
_SOURCE_HEADER_RE = re.compile(r"^\[\d{4}-\d{2}-\d{2}[^\]]*\]\s*source=\S+\s*$", re.I | re.M)
_TECHNICAL_NOTE_RE = re.compile(
    r"^\s*source=mail_stage\b.*|\brow=[0-9a-f-]{36}\b|^\s*mail_stage_item=",
    re.I,
)


def is_technical_note_line(line: str) -> bool:
    stripped = str(line or "").strip()
    if not stripped:
        return False
    if _TECHNICAL_NOTE_RE.search(stripped):
        return True
    if _SOURCE_HEADER_RE.match(stripped):
        return True
    return False
_BULLET_LINE_RE = re.compile(r"^\s*-\s*(.+?):\s*(.+)$")


def looks_like_html(value: str | None) -> bool:
    raw = str(value or "").strip()
    if not raw:
        return False
    lower = raw.lower()
    return "<p" in lower or "<br" in lower or "<ul" in lower or "<li" in lower


def _linkify_urls(text: str) -> str:
    parts: list[str] = []
    last = 0
    for match in _URL_RE.finditer(text):
        before = text[last : match.start()]
        if before:
            parts.append(html.escape(before))
        url = match.group(0).rstrip(".,;)")
        suffix = match.group(0)[len(url) :]
        parts.append(f'<a href="{html.escape(url, quote=True)}">{html.escape(url)}</a>')
        if suffix:
            parts.append(html.escape(suffix))
        last = match.end()
    tail = text[last:]
    if tail:
        parts.append(html.escape(tail))
    return "".join(parts) if parts else html.escape(text)


def format_customer_notes_html(value: str | None) -> str | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    if looks_like_html(raw):
        return raw

    lines = raw.splitlines()
    while lines and not lines[0].strip():
        lines.pop(0)
    if lines and _SOURCE_HEADER_RE.match(lines[0].strip()):
        lines.pop(0)
    while lines and not lines[0].strip():
        lines.pop(0)

    blocks: list[str] = []
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        if is_technical_note_line(stripped):
            continue
        bullet = _BULLET_LINE_RE.match(stripped)
        if bullet:
            label = bullet.group(1).strip()
            body = bullet.group(2).strip()
            blocks.append(f"<p><strong>{html.escape(label)}:</strong> {_linkify_urls(body)}</p>")
            continue
        if stripped.startswith("- "):
            blocks.append(f"<p>{_linkify_urls(stripped[2:].strip())}</p>")
            continue
        blocks.append(f"<p>{_linkify_urls(stripped)}</p>")

    return "\n".join(blocks) if blocks else None


def append_customer_notes_html(existing: str | None, addition_html: str) -> str:
    existing_clean = (existing or "").strip()
    addition_clean = (addition_html or "").strip()
    if not existing_clean:
        return addition_clean
    if not addition_clean:
        return existing_clean
    return f"{existing_clean}\n\n{addition_clean}".strip()
