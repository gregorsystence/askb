#!/usr/bin/env python3
"""Smoke: incoming invoice prefill follows linear default (DB party, auto amounts only)."""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models.mail_stage import MailStageAttachment, MailStageItem
from app.services.email_stage import build_attachment_invoice_preview

POLISH_SAMPLE = """
FAKTURA nr 5/2026
Sprzedawca:
Daniel Turczynowicz
Suszki 24
59-700 Bolesławiec
NIP: 6121891283

Nabywca:
ASKB Anlagenservice
Kai Bischoff
Heidestraße 24A
06901 Kemberg
DE353882328

Ist verpflichtet, auf den oben genannten Nettobetrag die gesetzliche Mehrwertsteuer in Höhe von 19% an sein zuständiges Finanzamt abzuführen.

Razem do zapłaty: 3 145,00 EUR
"""


def _session():
    url = open("/root/askb/backend/.env").read().split("DATABASE_URL=")[1].split("\n")[0].strip().strip('"')
    return sessionmaker(bind=create_engine(url))()


def test_db_party_beats_ocr_garbage() -> None:
    db = _session()
    try:
        item = MailStageItem(
            mailbox="danielturczynowicz2@gmail.com",
            message_id=f"smoke-linear-{uuid4()}",
            sender_email="danielturczynowicz2@gmail.com",
            sender_name="Daniel Turczynowicz",
            entity_kind="subunternehmerkontakt",
            classification_type="subcontractor_invoice",
        )
        db.add(item)
        db.flush()
        attachment = MailStageAttachment(
            mail_stage_item_id=item.id,
            attachment_name="Turczynowicz_FV_5_2026.pdf",
            file_hash=hashlib.sha256(b"turczynowicz-fv").hexdigest(),
            storage_path="/tmp/Turczynowicz_FV_5_2026.pdf",
            ocr_text=POLISH_SAMPLE,
            extracted_features={
                "translation_text_de": POLISH_SAMPLE,
                "classification_hint": "subcontractor_invoice",
                "invoice_no": "5/2026",
                "amount_gross_hint": "3145.00",
                "tax_exchange_hint": True,
            },
        )
        item.attachments = [attachment]
        db.add(attachment)
        db.flush()

        preview = build_attachment_invoice_preview(item, attachment, allow_llm_fallback=False)
        prefill = preview.get("prefill") or {}
        meta = preview.get("field_meta") or {}

        street = str(prefill.get("recipient_street") or "")
        assert "mehrwertsteuer" not in street.lower(), prefill
        assert "gesetzliche" not in street.lower(), prefill
        city = str(prefill.get("recipient_city") or "")
        assert city.lower() != "suszki", prefill
        recipient_street_src = str(meta.get("recipient_street", {}).get("source") or "")
        assert recipient_street_src in {"db_mandant_validated", "db_mandant", "db_mandant_contact_default"}, meta.get("recipient_street")
        assert str(prefill.get("invoice_nr") or "").startswith("5/"), prefill
        gross = str(prefill.get("value_gross_euro") or "").replace(",", ".")
        assert gross in {"3145.00", "3145.0"}, prefill
    finally:
        db.rollback()
        db.close()


if __name__ == "__main__":
    test_db_party_beats_ocr_garbage()
    print("smoke_invoice_linear_default_prefill: OK")
