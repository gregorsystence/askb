#!/usr/bin/env python3
"""Reclassify committed Systence invoices misfiled as tax_certificate."""
from __future__ import annotations

import shutil
import sys
from pathlib import Path
from uuid import UUID

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import select

from app.core.db import SessionLocal
from app.models._base import OwnerKind
from app.models.document import Document, DocumentType
from app.models.mail_stage import MailStageAttachment, MailStageItem
from app.services import document_invoices as document_invoices_service
from app.services.matchers.classification_arbitrator import arbitrate_doc_type_signals

TARGET_DOC_IDS = (
    UUID("685d944d-5f85-4b56-950d-b2306e46c105"),
    UUID("6a36f6ed-2e5e-4862-81e2-ca3bc35bbd5a"),
)
STAGE_ATTACHMENT_IDS = (
    UUID("4c98dbe4-0df9-450b-9746-b88f6b90d1a1"),
)
SYSTENCE_SUPPLIER_ID = UUID("b2c23e52-ccea-4bcd-a931-05c5ce42fb3f")


def _relocate_invoice_file(old_path: Path) -> Path:
    parts = list(old_path.parts)
    if "taxcertificate" not in parts:
        return old_path
    new_parts = ["supplierinvoice" if p == "taxcertificate" else p for p in parts]
    new_path = Path(*new_parts)
    new_path.parent.mkdir(parents=True, exist_ok=True)
    if old_path.exists() and old_path != new_path:
        shutil.move(str(old_path), str(new_path))
    return new_path


def fix_document(db, doc_id: UUID) -> dict:
    doc = db.get(Document, doc_id)
    if doc is None or doc.deleted_at is not None:
        raise ValueError(f"document_not_found:{doc_id}")

    supplier_type = db.execute(
        select(DocumentType).where(DocumentType.code == "supplier_invoice").limit(1)
    ).scalar_one_or_none()
    if supplier_type is None:
        raise ValueError("supplier_invoice document type missing")

    old_path = Path(str(doc.file_path or ""))
    new_path = _relocate_invoice_file(old_path)

    doc.document_type_id = supplier_type.id
    doc.owner_kind = OwnerKind.supplier.value
    doc.owner_id = SYSTENCE_SUPPLIER_ID
    doc.file_path = str(new_path)

    payload = {
        "sender_type": "lieferant",
        "sender_reference_id": str(SYSTENCE_SUPPLIER_ID),
        "sender_company": "Systence",
        "sender_email": "g.anthes@systence.de",
        "invoice_type": "incoming",
        "classification_status": "not_finalized",
        "invoices_text_original": doc.ocr_text,
        "invoice_text_german": doc.translation_text_de,
    }
    invoice = document_invoices_service.upsert_invoice_by_document_id(
        db,
        document_id=doc.id,
        payload=payload,
    )
    invoice.file_path = str(new_path)
    invoice.original_filename = doc.original_filename
    db.flush()
    return {
        "document_id": str(doc.id),
        "invoice_id": str(invoice.id),
        "file_path": str(new_path),
        "original_filename": doc.original_filename,
    }


def fix_stage_attachment(db, attachment_id: UUID) -> dict | None:
    att = db.get(MailStageAttachment, attachment_id)
    if att is None:
        return None
    item = db.get(MailStageItem, att.mail_stage_item_id)
    if item is None:
        return None
    features = dict(att.extracted_features or {})
    text = str(features.get("translation_text_de") or att.ocr_text or "")
    signal_code, reasons = arbitrate_doc_type_signals(
        subject=item.subject,
        sender=item.sender_email,
        attachment_names=[att.attachment_name],
        document_text=text,
        heuristic_code=str(att.extracted_classification or "tax_certificate"),
    )
    if not signal_code or signal_code == att.extracted_classification:
        return None
    att.extracted_classification = signal_code
    features["classification_hint"] = signal_code
    features["classification_arbitration_override"] = reasons
    att.extracted_features = features
    db.flush()
    return {
        "attachment_id": str(att.id),
        "attachment_name": att.attachment_name,
        "classification": signal_code,
    }


def main() -> int:
    db = SessionLocal()
    try:
        results = []
        for doc_id in TARGET_DOC_IDS:
            results.append(fix_document(db, doc_id))
        for att_id in STAGE_ATTACHMENT_IDS:
            stage_result = fix_stage_attachment(db, att_id)
            if stage_result:
                results.append(stage_result)
        db.commit()
        for row in results:
            print(row)
        print("fix_anthez_systence_invoice_misclass: OK")
        return 0
    except Exception as exc:
        db.rollback()
        print(f"fix_anthez_systence_invoice_misclass: FAIL {exc}")
        return 1
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
