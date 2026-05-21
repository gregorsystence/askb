"""Smoke checks for Mailpostfach MUA V3 endpoints and payload validation."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from uuid import uuid4

from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.schemas.email_stage import (  # noqa: E402
    MailboxAttachmentRead,
    MailboxMessageDetailRead,
    MailboxReplyRequest,
    MailboxSendRequest,
)


def main() -> int:
    violations: list[str] = []

    es_src = (ROOT / "backend/app/services/email_stage.py").read_text(encoding="utf-8")
    gm_src = (ROOT / "backend/app/services/graph_mail.py").read_text(encoding="utf-8")
    route_src = (ROOT / "backend/app/api/routes/mail_stage.py").read_text(encoding="utf-8")
    fe_src = (ROOT / "frontend/src/pages/MailboxPage.jsx").read_text(encoding="utf-8")
    fe_feat_src = (ROOT / "frontend/src/features/mailbox/MailboxAttachmentViewer.jsx").read_text(encoding="utf-8")

    for marker, label in (
        ("def get_mailbox_message_detail", "detail_service_missing"),
        ("def build_mailbox_message_detail_response", "detail_response_builder_missing"),
        ("def resolve_mailbox_attachment_target", "attachment_target_resolver_missing"),
        ("def enrich_mailbox_attachment_read", "attachment_enrich_missing"),
        ("def send_mailbox_message", "send_service_missing"),
        ("def reply_mailbox_message", "reply_service_missing"),
        ("def store_mailbox_compose_upload", "compose_upload_missing"),
        ("body_text", "detail_body_text_missing"),
        ("to_addrs = _normalize_email_list(to)", "send_to_addrs_bugfix_missing"),
        ("has_attachments: bool | None = None", "list_has_attachments_filter_missing"),
        ("mail_type_code: str | None = None", "list_mail_type_filter_missing"),
        ("attachment_classification_code: str | None = None", "list_attachment_classification_filter_missing"),
    ):
        if marker not in es_src:
            violations.append(label)

    for marker, label in (
        ("def send_mail", "graph_send_missing"),
        ("def reply_to_message", "graph_reply_missing"),
    ):
        if marker not in gm_src:
            violations.append(label)

    for marker, label in (
        ('"/mailbox/messages/{email_id}"', "detail_route_missing"),
        ('"/mailbox/send"', "send_route_missing"),
        ('"/mailbox/compose/upload"', "upload_route_missing"),
        ('"/mailbox/messages/{email_id}/reply"', "reply_route_missing"),
        ("build_mailbox_message_detail_response", "detail_route_uses_builder_missing"),
        ("mail_type_code: str | None = None", "route_mail_type_filter_missing"),
        ("has_attachments: bool | None = None", "route_has_attachments_filter_missing"),
        ("ValidationError", "detail_validation_handling_missing"),
    ):
        if marker not in route_src:
            violations.append(label)

    for marker, label in (
        ("mailboxMessageDetail", "frontend_detail_api_missing"),
        ("mailboxComposeUpload", "frontend_upload_api_missing"),
        ("mailboxSend", "frontend_send_api_missing"),
        ("Nachrichtentext", "frontend_body_panel_missing"),
        ("Drag & Drop", "frontend_dnd_missing"),
        ("Alle Mail-Typen", "frontend_mail_type_filter_missing"),
        ("Alle Klassifizierungen", "frontend_attachment_classification_filter_missing"),
        ("Mit Anhang", "frontend_has_attachments_filter_missing"),
        ("MailboxAttachmentViewer", "frontend_attachment_viewer_missing"),
        ("documents_email", "frontend_db_only_notice_missing"),
    ):
        if marker not in fe_src:
            violations.append(label)

    for marker, label in (
        ("mailbox-attachment-viewer", "attachment_viewer_iframe_missing"),
        ("loadMailboxAttachmentBlob", "attachment_blob_loader_missing"),
    ):
        if marker not in fe_feat_src and marker not in (ROOT / "frontend/src/features/mailbox/mailboxAttachmentApi.js").read_text(encoding="utf-8"):
            violations.append(label)

    try:
        MailboxSendRequest.model_validate(
            {
                "to": ["test@example.com"],
                "subject": "Smoke",
                "body_text": "Hello",
            }
        )
        MailboxSendRequest.model_validate(
            {
                "to": ["test@example.com"],
                "subject": "Smoke",
                "body_text": "Hello",
                "document_type_code": "other",
            }
        )
    except ValidationError as exc:
        violations.append(f"send_schema_invalid:{exc}")

    try:
        MailboxReplyRequest.model_validate({"body_text": "Reply body"})
    except ValidationError as exc:
        violations.append(f"reply_schema_invalid:{exc}")

    try:
        MailboxMessageDetailRead.model_validate(
            {
                "id": uuid4(),
                "mailbox": "test@example.com",
                "message_id_o365": "msg-1",
                "has_attachments": False,
                "processing_state": "committed",
                "body_text": "Sample body",
                "sender_email": "sender@example.com",
                "attachments": [],
                "matches": [],
                "recipients": [],
            }
        )
    except ValidationError as exc:
        violations.append(f"detail_schema_invalid:{exc}")

    try:
        MailboxAttachmentRead.model_validate(
            {
                "id": uuid4(),
                "attachment_name": "invoice.pdf",
                "file_hash": "abc123",
                "storage_data_table": "documents_invoices",
                "storage_ref_id": uuid4(),
                "classification_type": "supplier_invoice",
                "viewer_kind": "invoice",
            }
        )
    except ValidationError as exc:
        violations.append(f"attachment_schema_invalid:{exc}")

    summary = {"violations": violations, "ok": not violations}
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 2 if violations else 0


if __name__ == "__main__":
    sys.exit(main())
