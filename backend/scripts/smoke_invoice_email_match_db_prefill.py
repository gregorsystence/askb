#!/usr/bin/env python3
"""Smoke: incoming invoice + exact_email match -> sender/recipient from DB (not OCR-only)."""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.models.contractor import Contractor
from app.models.mail_stage import MailStageAttachment, MailStageItem
from app.models.mandant import Mandant
from app.models.mandant_contact import MandantContact
from app.services.email_stage import build_attachment_invoice_preview
from app.services.matchers.invoice_bool import resolve_mandant_recipient_by_email

POLISH_FAKTURA = """
Wartość
3 420,00 EUR
Faktura numer
2/02/2026
Sprzedawca
Nabywca
NIP 6152078577
"""


def _session():
    url = open("/root/askb/backend/.env").read().split("DATABASE_URL=")[1].split("\n")[0].strip().strip('"')
    return sessionmaker(bind=create_engine(url))()


def test_mandant_recipient_by_internal_email() -> None:
    db = _session()
    try:
        contact = db.execute(
            select(MandantContact).where(
                MandantContact.deleted_at.is_(None),
                MandantContact.email.ilike("%@askb.%"),
            ).limit(1)
        ).scalar_one_or_none()
        if contact is None:
            print("SKIP: no askb mandant contact in DB")
            return
        mandant, fields, meta = resolve_mandant_recipient_by_email(
            db,
            mailbox="kai.bischoff@askb.eu",
            recipient_emails=[str(contact.email)],
        )
        assert mandant is not None, meta
        assert str(fields.get("recipient_company") or "").strip(), fields
        assert meta.get("validated"), meta
    finally:
        db.close()


def test_exact_email_contractor_sender_prefill() -> None:
    db = _session()
    try:
        contractor = db.execute(
            select(Contractor).where(
                Contractor.deleted_at.is_(None),
                Contractor.contractor_email.is_not(None),
            ).limit(1)
        ).scalar_one_or_none()
        if contractor is None:
            print("SKIP: no contractor with email")
            return
        item = MailStageItem(
            mailbox="kai.bischoff@askb.eu",
            message_id=f"smoke-email-prefill-{uuid4()}",
            sender_email=str(contractor.contractor_email).lower(),
            sender_name=contractor.contractor_name,
            entity_kind="subunternehmer",
            prematch_entity_id=str(contractor.id),
            prematch_label=contractor.contractor_name,
            classification_type="subcontractor_invoice",
            matching_reasons={
                "identity_source": "exact_email",
                "mail_classification": "email_rechnungen",
                "recipient_addresses": ["kai.bischoff@askb.eu"],
                "mail_direction": "received",
            },
        )
        db.add(item)
        db.flush()
        attachment = MailStageAttachment(
            mail_stage_item_id=item.id,
            attachment_name="faktura-2-02-2026.pdf",
            file_hash=hashlib.sha256(b"smoke-faktura-email-prefill").hexdigest(),
            storage_path="/tmp/faktura-2-02-2026.pdf",
            ocr_text=POLISH_FAKTURA,
            extracted_features={
                "translation_text_de": POLISH_FAKTURA,
                "classification_hint": "subcontractor_invoice",
                "amount_gross_hint": "3420.00",
            },
        )
        db.add(attachment)
        db.flush()

        preview = build_attachment_invoice_preview(item, attachment, allow_llm_fallback=False)
        prefill = preview.get("prefill") or {}
        meta = preview.get("field_meta") or {}

        assert str(prefill.get("sender_company") or prefill.get("sender_name") or "").strip(), prefill
        sender_src = str(meta.get("sender_company", {}).get("source") or meta.get("sender_name", {}).get("source") or "")
        assert sender_src in {"db_entity", "db_contractor", "db_mandant_validated"}, meta
        assert str(prefill.get("recipient_company") or "").strip(), prefill
        recipient_src = str(meta.get("recipient_street", {}).get("source") or meta.get("recipient_company", {}).get("source") or "")
        assert recipient_src in {"db_mandant_validated", "db_mandant", "db_mandant_contact_default"}, meta
    finally:
        db.rollback()
        db.close()


if __name__ == "__main__":
    test_mandant_recipient_by_internal_email()
    test_exact_email_contractor_sender_prefill()
    print("OK smoke_invoice_email_match_db_prefill")
