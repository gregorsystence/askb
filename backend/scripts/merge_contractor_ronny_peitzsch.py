#!/usr/bin/env python3
"""Merge duplicate Ronny Peitzsch contractor records and relink documents/invoices."""
from __future__ import annotations

import re
import sys
from datetime import UTC, datetime
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from sqlalchemy import or_, select

from app.core.db import SessionLocal
from app.models.contractor import Contractor
from app.models.document import Document
from app.models.document_invoice import DocumentInvoice


def _normalize_name(last_name: str, first_name: str | None) -> str:
    parts = [re.sub(r"[^a-z0-9]+", "_", (first_name or "").strip().lower()), re.sub(r"[^a-z0-9]+", "_", last_name.strip().lower())]
    return "_".join(p for p in parts if p)[:255]


def main() -> int:
    db = SessionLocal()
    try:
        contractors = db.execute(
            select(Contractor).where(
                Contractor.deleted_at.is_(None),
                or_(
                    Contractor.contractor_name.ilike("%peitzsch%"),
                    Contractor.contractor_first_name.ilike("%ronny%"),
                ),
            )
        ).scalars().all()
        if not contractors:
            print("no Peitzsch/Ronny contractors found")
            return 0

        canonical = next(
            (c for c in contractors if c.contractor_name == "Peitzsch" and c.contractor_first_name == "Ronny"),
            contractors[0],
        )
        canonical.contractor_name = "Peitzsch"
        canonical.contractor_first_name = "Ronny"
        canonical.contractor_name_normalized = _normalize_name("Peitzsch", "Ronny")

        moved_docs = 0
        merged_invoices = 0
        for duplicate in contractors:
            if duplicate.id == canonical.id:
                continue
            docs = db.execute(
                select(Document).where(
                    Document.deleted_at.is_(None),
                    Document.owner_kind == "contractor",
                    Document.owner_id == duplicate.id,
                )
            ).scalars().all()
            for doc in docs:
                doc.owner_id = canonical.id
                moved_docs += 1
            invs = db.execute(
                select(DocumentInvoice).where(
                    DocumentInvoice.deleted_at.is_(None),
                    DocumentInvoice.sender_reference_id == str(duplicate.id),
                )
            ).scalars().all()
            for inv in invs:
                inv.sender_reference_id = str(canonical.id)
                merged_invoices += 1
            duplicate.deleted_at = datetime.now(UTC)

        for inv in db.execute(
            select(DocumentInvoice).where(
                DocumentInvoice.deleted_at.is_(None),
                DocumentInvoice.new_filename.ilike("%peitzsch%"),
            )
        ).scalars():
            if inv.sender_reference_id != str(canonical.id):
                inv.sender_reference_id = str(canonical.id)
                merged_invoices += 1

        for doc in db.execute(
            select(Document).where(
                Document.deleted_at.is_(None),
                Document.owner_kind == "contractor",
                or_(
                    Document.original_filename.ilike("%ronny%"),
                    Document.new_filename.ilike("%ronny%"),
                ),
            )
        ).scalars():
            if doc.owner_id != canonical.id:
                doc.owner_id = canonical.id
                moved_docs += 1

        for inv in db.execute(
            select(DocumentInvoice).where(
                DocumentInvoice.deleted_at.is_(None),
                DocumentInvoice.sender_reference_id == str(canonical.id),
            )
        ).scalars():
            if inv.mime_type in {None, "", "application/octet-stream"}:
                inv.mime_type = "application/pdf"

        db.commit()
        print(
            {
                "canonical_id": str(canonical.id),
                "duplicates_merged": max(0, len(contractors) - 1),
                "moved_documents": moved_docs,
                "invoices_relinked": merged_invoices,
                "contractor_name": canonical.contractor_name,
                "contractor_first_name": canonical.contractor_first_name,
            }
        )
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
