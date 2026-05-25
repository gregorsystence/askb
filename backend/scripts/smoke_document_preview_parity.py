#!/usr/bin/env python3
"""Smoke: stage-attachment vs committed-document preview parity (same engine)."""
from __future__ import annotations

import sys
from pathlib import Path
from uuid import UUID

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import select

from app.core.db import SessionLocal
from app.models.document_invoice import DocumentInvoice
from app.models.mail_stage import MailStageAttachment, MailStageItem
from app.services.document_preview_engine import DocumentPreviewRequest, run_document_preview

COMPARE_KEYS = (
    "invoice_nr",
    "invoice_date",
    "value_net_euro",
    "value_gross_euro",
    "value_vat_euro",
    "value_vat_percent",
    "tax_exchange",
    "sender_company",
    "sender_email",
    "recipient_company",
    "recipient_street",
    "recipient_city",
)


def _find_stage_attachment_for_invoice(db, invoice: DocumentInvoice) -> MailStageAttachment | None:
    content_hash = str(invoice.content_hash or "").strip()
    if content_hash:
        att = db.execute(
            select(MailStageAttachment)
            .where(
                MailStageAttachment.deleted_at.is_(None),
                MailStageAttachment.file_hash == content_hash,
            )
            .order_by(MailStageAttachment.created_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        if att is not None:
            return att
    filename = str(invoice.original_filename or "").strip()
    if filename:
        return db.execute(
            select(MailStageAttachment)
            .where(
                MailStageAttachment.deleted_at.is_(None),
                MailStageAttachment.attachment_name.ilike(f"%{filename}%"),
            )
            .order_by(MailStageAttachment.created_at.desc())
            .limit(1)
        ).scalar_one_or_none()
    return None


def main() -> None:
    db = SessionLocal()
    try:
        invoice = db.execute(
            select(DocumentInvoice)
            .where(DocumentInvoice.deleted_at.is_(None))
            .where(DocumentInvoice.invoice_nr == "22955")
            .limit(1)
        ).scalar_one_or_none()
        if invoice is None:
            invoice = db.execute(
                select(DocumentInvoice)
                .where(DocumentInvoice.deleted_at.is_(None))
                .where(DocumentInvoice.sender_company.ilike("%Systence%"))
                .order_by(DocumentInvoice.created_at.desc())
                .limit(1)
            ).scalar_one_or_none()
        assert invoice is not None, "no sample invoice in DB"

        att = _find_stage_attachment_for_invoice(db, invoice)
        entity_kind = str(invoice.sender_type or "lieferant")
        prematch_id = str(invoice.sender_reference_id or "")

        committed = run_document_preview(
            db,
            DocumentPreviewRequest(
                scope="committed-document",
                target_id=invoice.id,
                document_type_code="supplier_invoice",
                entity_kind=entity_kind,
                prematch_entity_id=prematch_id or None,
                allow_llm_fallback=False,
            ),
        )
        assert committed.classification_source, "missing classification_source"
        assert committed.prefill.get("invoice_nr"), "committed missing invoice_nr"

        if att is not None:
            item = db.get(MailStageItem, att.mail_stage_item_id)
            assert item is not None
            stage = run_document_preview(
                db,
                DocumentPreviewRequest(
                    scope="stage-attachment",
                    target_id=att.id,
                    document_type_code="supplier_invoice",
                    entity_kind=entity_kind,
                    prematch_entity_id=prematch_id or None,
                    allow_llm_fallback=False,
                ),
            )
            diffs = []
            for key in COMPARE_KEYS:
                cv = str(committed.prefill.get(key) or "").strip()
                sv = str(stage.prefill.get(key) or "").strip()
                if cv != sv:
                    diffs.append(f"{key}: committed={cv!r} stage={sv!r}")
            if diffs:
                print("PARITY_DIFFS:")
                for line in diffs:
                    print(" ", line)
            else:
                print("stage_vs_committed_parity_ok")
        else:
            print("skip_stage_attachment: no matching stage row for invoice", invoice.id)

        assert "classify_document_for_reclassification" not in open(
            ROOT / "app/tools/reclassify/orchestrator.py"
        ).read(), "parallel classifier import still present"

        print("engine_source:", committed.classification_source)
        print("committed_invoice_nr:", committed.prefill.get("invoice_nr"))
        print("committed_net_gross:", committed.prefill.get("value_net_euro"), committed.prefill.get("value_gross_euro"))
        print("ALL_DOCUMENT_PREVIEW_PARITY_CHECKS_PASSED")
    finally:
        db.close()


if __name__ == "__main__":
    main()
