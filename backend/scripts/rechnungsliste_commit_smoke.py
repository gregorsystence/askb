"""Smoke for invoice list error formatting + commit duplicate detection."""
from __future__ import annotations

import inspect
from datetime import date
from uuid import uuid4

from app.core.db import SessionLocal
from app.models.document_invoice import DocumentInvoice
from app.services.document_invoices import find_invoice_duplicate_by_business_key


def _assert_readable_error_pattern() -> None:
    src = open("/root/askb/frontend/src/pages/DocumentsInvoicesPage.jsx", encoding="utf-8").read()
    assert "invoice_validation_error" in src
    assert "Array.isArray(detail)" in src
    assert "invoiceFileBlob" in src
    assert "fileUrl" not in src or "invoiceFileBlob" in src


def _assert_commit_item_results_schema() -> None:
    from app.schemas.email_stage import EmailStageBatchCommitResponse, EmailStageCommitItemResult

    assert EmailStageCommitItemResult.model_fields["status"]
    assert "item_results" in EmailStageBatchCommitResponse.model_fields


def _assert_duplicate_lookup() -> None:
    db = SessionLocal()
    try:
        existing_id = uuid4()
        row = DocumentInvoice(
            id=existing_id,
            content_hash="hash-a",
            storage_data_table="documents_invoices",
            sender_type="lieferant",
            sender_reference_id=str(uuid4()),
            invoice_nr="71/2026/ATA",
            invoice_date=date(2020, 4, 29),
            classification_status="not_finalized",
        )
        db.add(row)
        db.commit()

        dup = find_invoice_duplicate_by_business_key(
            db,
            sender_type=row.sender_type,
            sender_reference_id=row.sender_reference_id,
            invoice_nr=row.invoice_nr,
            invoice_date=row.invoice_date.isoformat(),
            content_hash="hash-b",
        )
        assert dup is not None
        assert dup.id == existing_id

        same_hash = find_invoice_duplicate_by_business_key(
            db,
            sender_type=row.sender_type,
            sender_reference_id=row.sender_reference_id,
            invoice_nr=row.invoice_nr,
            invoice_date=row.invoice_date.isoformat(),
            content_hash="hash-a",
        )
        assert same_hash is None

        row.deleted_at = row.updated_at
        db.commit()
    finally:
        db.close()


def _assert_commit_returns_item_results() -> None:
    from app.services import email_stage

    src = inspect.getsource(email_stage.batch_commit_stage_items)
    assert "item_results" in src
    assert "duplicate_skipped" in inspect.getsource(email_stage._commit_stage_item_strict)


def main() -> None:
    _assert_readable_error_pattern()
    _assert_commit_item_results_schema()
    _assert_duplicate_lookup()
    _assert_commit_returns_item_results()
    print("rechnungsliste_commit_smoke_ok")


if __name__ == "__main__":
    main()
