"""Generic Microsoft Graph mail send PI."""
from __future__ import annotations

from typing import Any

from app.services.graph_mail import GraphMailClient, GraphMailError


def send_mail(
    *,
    mailbox: str,
    to: list[str],
    subject: str,
    body_html: str,
    attachments: list[dict[str, Any]] | None = None,
) -> None:
    client = GraphMailClient()
    message: dict[str, Any] = {
        "subject": subject,
        "body": {"contentType": "HTML", "content": body_html},
        "toRecipients": [{"emailAddress": {"address": addr}} for addr in to if addr],
    }
    if attachments:
        message["attachments"] = attachments
    client.send_mail(mailbox, message=message)


__all__ = ["send_mail", "GraphMailError"]
