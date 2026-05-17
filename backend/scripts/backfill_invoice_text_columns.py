"""Backfill documents_invoices text columns from documents OCR/translation."""
from __future__ import annotations

from sqlalchemy import select

from app.core.db import SessionLocal
from app.models.document import Document
from app.models.document_invoice import DocumentInvoice


def run(limit: int = 5000) -> dict[str, int]:
    db = SessionLocal()
    try:
        rows = db.execute(
            select(DocumentInvoice, Document)
            .join(Document, Document.id == DocumentInvoice.document_id)
            .where(DocumentInvoice.deleted_at.is_(None), Document.deleted_at.is_(None))
            .limit(max(1, int(limit)))
        ).all()
        updated = 0
        for inv, doc in rows:
            changed = False
            if not (inv.invoices_text_original or "").strip() and (doc.ocr_text or "").strip():
                inv.invoices_text_original = doc.ocr_text
                changed = True
            if not (inv.invoice_text_german or "").strip() and (doc.translation_text_de or "").strip():
                inv.invoice_text_german = doc.translation_text_de
                changed = True
            if changed:
                updated += 1
        db.commit()
        return {"checked": len(rows), "updated": updated}
    finally:
        db.close()


if __name__ == "__main__":
    result = run()
    print(result)

