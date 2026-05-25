#!/usr/bin/env python3
"""Smoke: Thomas Bäumel proxy-forward — invoice parties from document, not mail sender."""
from __future__ import annotations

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
from app.services.matchers.invoice_bool import (
    find_best_supplier_by_invoice_text,
    invoice_mentions_thomas_baeumel_or_askb_party,
    is_thomas_baeumel_mail_sender,
    resolve_invoice_parties,
)

DANUTA_SAMPLE = """
FAKTURA VAT NR FV/2026/001
Data wystawienia: 15.02.2026

Sprzedawca:
Danuta Woźniak ATA Services
ul. Przykładowa 5
41-500 Chorzów
NIP: 1234567890
Email: danuta.wozniak@ataservices.pl

Nabywca:
IASP SPÓŁKA Z OGRANICZONĄ ODPOWIEDZIALNOŚCIĄ
ul. Fabryczna 1
41-500 Chorzów
NIP: 9876543210

Razem do zapłaty: 5 000,00 PLN
"""

THOMAS_SAMPLE = """
Rechnung Nr 2026-01
Rechnungssteller:
Thomas Bäumel
Bäumel Anlagenservice
NIP PL1234567890
Rechnungsempfänger:
ASKB Anlagenservice GmbH
"""


def _session():
    url = open("/root/askb/backend/.env").read().split("DATABASE_URL=")[1].split("\n")[0].strip().strip('"')
    return sessionmaker(bind=create_engine(url))()


def test_thomas_mail_sender_gate() -> None:
    assert is_thomas_baeumel_mail_sender("Thomas_Baeumel@web.de")
    assert is_thomas_baeumel_mail_sender("thomas_baeumel@web.de")
    assert not is_thomas_baeumel_mail_sender("kai.bischoff@askb.eu")


def test_danuta_invoice_not_thomas_party() -> None:
    assert not invoice_mentions_thomas_baeumel_or_askb_party(DANUTA_SAMPLE, {})


def test_thomas_invoice_is_party() -> None:
    assert invoice_mentions_thomas_baeumel_or_askb_party(THOMAS_SAMPLE, {})


def test_supplier_match_danuta() -> None:
    db = _session()
    supplier, meta = find_best_supplier_by_invoice_text(db, invoice_text=DANUTA_SAMPLE, ocr_party={})
    assert supplier is not None, meta
    label = str(supplier.company or supplier.name).lower()
    assert "ata" in label or "danuta" in label
    db.close()


def test_proxy_preview_uses_document_parties() -> None:
    db = _session()
    item = MailStageItem(
        mailbox="kai@askb.eu",
        message_id=f"smoke-proxy-{uuid4()}",
        sender_email="Thomas_Baeumel@web.de",
        sender_name="Thomas Bäumel",
        subject="FW: Faktura ATA Services",
        entity_kind="mandantkontakt",
        classification_type="supplier_invoice",
    )
    item.matching_reasons = {"mail_direction": "received"}
    db.add(item)
    db.flush()
    attachment = MailStageAttachment(
        mail_stage_item_id=item.id,
        attachment_name="Faktura_ATA_Services.pdf",
        file_hash="0" * 64,
        storage_path="/tmp/smoke-proxy.pdf",
        extracted_classification="supplier_invoice",
        ocr_text=DANUTA_SAMPLE,
    )
    item.attachments = [attachment]
    db.add(attachment)
    db.flush()

    party_result = resolve_invoice_parties(
        db,
        item=item,
        invoice_text=DANUTA_SAMPLE,
        invoice_type="incoming",
        ocr_party={},
        matching_context={},
    )
    assert party_result.get("proxy_mail_sender_edge_case") is True
    sender = party_result.get("sender_fields") or {}
    recipient = party_result.get("recipient_fields") or {}
    assert "Bäumel" not in str(sender.get("sender_name") or "")
    assert "Bäumel" not in str(sender.get("sender_company") or "")
    sender_company = str(sender.get("sender_company") or sender.get("sender_name") or "").lower()
    assert "ata" in sender_company or "danuta" in sender_company
    assert "IASP" in str(recipient.get("recipient_company") or "")

    preview = build_attachment_invoice_preview(item, attachment, allow_llm_fallback=False)
    prefill = preview.get("prefill") or {}
    assert preview.get("proxy_mail_sender_edge_case") is True
    assert "Bäumel" not in str(prefill.get("sender_company") or "")
    assert "Bäumel" not in str(prefill.get("sender_name") or "")
    assert "IASP" in str(prefill.get("recipient_company") or "")
    db.rollback()
    db.close()


def test_normal_thomas_subcontractor_invoice_keeps_baumel() -> None:
    db = _session()
    item = MailStageItem(
        mailbox="kai@askb.eu",
        message_id=f"smoke-normal-{uuid4()}",
        sender_email="Thomas_Baeumel@web.de",
        sender_name="Thomas Bäumel",
        subject="Rechnung Bäumel",
        entity_kind="subunternehmer",
        prematch_entity_id="e6134c4b-6eb4-4638-911d-645d5ff775e0",
        classification_type="subcontractor_invoice",
    )
    item.matching_reasons = {"mail_direction": "received", "identity_source": "exact_email"}
    party_result = resolve_invoice_parties(
        db,
        item=item,
        invoice_text=THOMAS_SAMPLE,
        invoice_type="incoming",
        ocr_party={"sender_name": "Bäumel", "sender_firstname": "Thomas"},
        matching_context={"identity_source": "exact_email"},
    )
    assert not party_result.get("proxy_mail_sender_edge_case")
    sender = party_result.get("sender_fields") or {}
    assert "Bäumel" in str(sender.get("sender_name") or sender.get("sender_company") or "")
    db.close()


def main() -> int:
    test_thomas_mail_sender_gate()
    test_danuta_invoice_not_thomas_party()
    test_thomas_invoice_is_party()
    test_supplier_match_danuta()
    test_proxy_preview_uses_document_parties()
    test_normal_thomas_subcontractor_invoice_keeps_baumel()
    print("smoke_thomas_baeumel_proxy_invoice: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
