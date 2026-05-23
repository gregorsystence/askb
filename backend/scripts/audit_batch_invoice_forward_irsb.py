#!/usr/bin/env python3
"""Audit all attachments on the IRSB batch-forward stage item."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from uuid import UUID

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models.mail_stage import MailStageAttachment, MailStageItem
from app.services.email_stage import (
    _attachment_classification_code,
    _effective_doc_type_code,
    _extract_invoice_party_fields,
    build_attachment_invoice_preview,
    list_stage_attachments,
    resolve_invoice_direction_context,
)
from app.services.matchers.email_bool import detect_batch_invoice_forward, recompute_item_matching

STAGE_ITEM_ID = UUID("735c3f44-f19e-4dc2-985b-6c4295cd6a01")


def _session():
    url = open("/root/askb/backend/.env").read().split("DATABASE_URL=")[1].split("\n")[0].strip().strip('"')
    return sessionmaker(bind=create_engine(url))()


def _audit_attachment(db, item: MailStageItem, att: MailStageAttachment) -> dict:
    features = dict(att.extracted_features or {})
    text = str(features.get("translation_text_de") or att.ocr_text or "")
    party_fields = _extract_invoice_party_fields(text)
    doc_type = _effective_doc_type_code(_attachment_classification_code(att, item))
    direction = resolve_invoice_direction_context(
        item,
        att,
        party_fields=party_fields,
        doc_type_code=doc_type,
    )
    preview = build_attachment_invoice_preview(item, att)
    prefill = dict(preview.get("prefill") or {})
    return {
        "attachment_id": str(att.id),
        "filename": att.attachment_name,
        "classification": doc_type,
        "invoice_type": direction.get("invoice_type"),
        "direction_reasons": direction.get("reasons"),
        "party_extract": party_fields,
        "sender_company": prefill.get("sender_company"),
        "recipient_company": prefill.get("recipient_company"),
        "contractor_match": preview.get("contractor_match"),
        "mandant_match": preview.get("mandant_match"),
        "contractor_id": prefill.get("contractor_id"),
        "mandant_id": (preview.get("mandant_match") or {}).get("mandant_id"),
    }


def main() -> int:
    db = _session()
    item = db.get(MailStageItem, STAGE_ITEM_ID)
    if item is None:
        print(f"Stage item {STAGE_ITEM_ID} not found")
        return 1

    attachments = list_stage_attachments(db, item_id=item.id)
    recompute_item_matching(db, item)
    db.commit()
    db.refresh(item)

    batch, batch_reasons = detect_batch_invoice_forward(
        mail_direction=(item.matching_reasons or {}).get("mail_direction"),
        sender_email=item.sender_email,
        subject=item.subject,
        body_preview=item.body_preview,
        attachment_names=[str(a.attachment_name or "") for a in attachments],
        identity_candidates=list((item.matching_reasons or {}).get("identity_candidates") or []),
    )

    report = {
        "stage_item_id": str(item.id),
        "subject": item.subject,
        "sender_email": item.sender_email,
        "mail_direction": (item.matching_reasons or {}).get("mail_direction"),
        "matching_status": item.matching_status,
        "entity_kind": item.entity_kind,
        "prematch_entity_id": item.prematch_entity_id,
        "batch_forward_detected": batch,
        "batch_forward_reasons": batch_reasons,
        "matching_reasons_batch_flag": bool((item.matching_reasons or {}).get("batch_invoice_forward")),
        "attachment_count": len(attachments),
        "attachments": [_audit_attachment(db, item, att) for att in attachments],
    }

    print(json.dumps(report, indent=2, ensure_ascii=False, default=str))

    tax_cert = [row for row in report["attachments"] if row["classification"] == "tax_certificate"]
    wrong_sender = [
        row
        for row in report["attachments"]
        if row.get("sender_company") and "bäumel" in str(row["sender_company"]).lower()
    ]
    missing_contractor = [
        row
        for row in report["attachments"]
        if row["classification"] in {"subcontractor_invoice", "supplier_invoice"} and not row.get("contractor_id")
    ]

    print("\n--- summary ---")
    print(f"attachments: {len(report['attachments'])}")
    print(f"tax_certificate misclass: {len(tax_cert)}")
    print(f"sender still Bäumel: {len(wrong_sender)}")
    print(f"invoice attachments without contractor_id: {len(missing_contractor)}")
    db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
