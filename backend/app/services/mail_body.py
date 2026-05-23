"""Normalize and persist full mail bodies (Graph body + HTML/plain split)."""
from __future__ import annotations

import html
import re
from html.parser import HTMLParser
from typing import TYPE_CHECKING, Any, Callable

if TYPE_CHECKING:
    from app.models.mail_stage import MailStageItem
    from app.services.graph_mail import GraphMessageBody


class _HTMLTextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._chunks: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs) -> None:  # noqa: ANN001
        if tag in {"script", "style", "head"}:
            self._skip_depth += 1
            return
        if tag in {"br"}:
            self._chunks.append("\n")
        elif tag in {"p", "div", "li", "tr", "h1", "h2", "h3", "h4", "blockquote"}:
            self._chunks.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style", "head"} and self._skip_depth > 0:
            self._skip_depth -= 1
            return
        if tag in {"p", "div", "li", "tr", "h1", "h2", "h3", "h4", "blockquote"}:
            self._chunks.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth <= 0 and data:
            self._chunks.append(data)

    def get_text(self) -> str:
        text = html.unescape("".join(self._chunks))
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        text = re.sub(r"[ \t]+\n", "\n", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip()


def html_to_plain_text(value: str | None) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    if "<" not in raw or ">" not in raw:
        return raw
    parser = _HTMLTextExtractor()
    try:
        parser.feed(raw)
        parser.close()
    except Exception:  # noqa: BLE001
        return re.sub(r"<[^>]+>", " ", raw)
    plain = parser.get_text()
    return plain or re.sub(r"<[^>]+>", " ", raw).strip()


def stage_item_mail_body_text(item: MailStageItem | None) -> str | None:
    if item is None:
        return None
    text = str(getattr(item, "body_text", None) or item.body_preview or "").strip()
    return text or None


def graph_body_to_stage_fields(
    body: GraphMessageBody,
    *,
    graph_preview: str | None = None,
    extract_signature: Callable[[str | None], str | None] | None = None,
) -> dict[str, Any]:
    from app.services.email_stage import _extract_signature

    signature_fn = extract_signature or _extract_signature
    content_type = str(body.content_type or "text").strip().lower()
    plain = str(body.plain_text or "").strip()
    html_body = str(body.html or "").strip() or None
    preview = str(graph_preview or body.preview or "").strip()
    return {
        "body_content_type": "html" if content_type == "html" else "text",
        "body_text": plain or None,
        "body_html": html_body if content_type == "html" and html_body else None,
        "body_preview": preview or (plain[:512] if plain else None),
        "signature_text": signature_fn(plain or preview or None),
    }


def apply_graph_message_body_to_stage_item(
    item: MailStageItem,
    body: GraphMessageBody,
    *,
    graph_preview: str | None = None,
    extract_signature: Callable[[str | None], str | None] | None = None,
) -> None:
    fields = graph_body_to_stage_fields(
        body,
        graph_preview=graph_preview,
        extract_signature=extract_signature,
    )
    item.body_content_type = fields["body_content_type"]
    item.body_text = fields["body_text"]
    item.body_html = fields["body_html"]
    item.body_preview = fields["body_preview"]
    item.signature_text = fields["signature_text"]
