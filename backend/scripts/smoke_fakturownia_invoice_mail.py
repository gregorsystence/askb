#!/usr/bin/env python3
"""Smoke: invoice mails must not be classified as newsletter from sender address alone."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.services.matchers.email_bool import (
    looks_email_newsletter,
    looks_like_invoice_mail,
    resolve_message_classification,
)
from app.services.matchers.invoice_bool import extract_invoice_number_hint


def _session():
    url = open("/root/askb/backend/.env").read().split("DATABASE_URL=")[1].split("\n")[0].strip().strip('"')
    return sessionmaker(bind=create_engine(url))()


def test_fakturownia_subject_not_newsletter() -> None:
    subject = "Faktura nr FV 26/03/01 (sprzedawca: Krzysztof Sułtanowski) / Rechnung Nummer FV 26/03/0"
    sender = "noreply@fakturownia.pl"
    assert looks_like_invoice_mail(subject=subject, attachment_names=["FV 26-03-01.pdf"])
    assert not looks_email_newsletter(subject=subject, body_preview="", sender_email=sender)
    db = _session()
    code, source = resolve_message_classification(
        db,
        subject=subject,
        sender_email=sender,
        sender_name="Krzysztof Sułtanowski",
        body_preview="",
        attachment_names=["FV 26-03-01.pdf"],
        locked_entity_kind="subunternehmer",
    )
    db.close()
    assert code == "subcontractor_invoice", (code, source)
    assert "newsletter" not in source


def test_fv_invoice_number_extraction() -> None:
    assert extract_invoice_number_hint("Faktura nr FV 26/03/01") == "FV 26/03/01"
    assert extract_invoice_number_hint("Faktura nr FV 2026/04\nSprzedawca: Test") == "FV 2026/04"


def test_noreply_sender_alone_is_not_newsletter() -> None:
    sender = "microsoft-noreply@microsoft.com"
    assert not looks_email_newsletter(
        subject="Rechnung für Microsoft 365 Business Standard einsehen",
        body_preview="",
        sender_email=sender,
    )


def test_invoice_with_attachment_uses_document_terms_not_newsletter() -> None:
    subject = "Rechnung für Microsoft 365 Business Standard einsehen"
    sender = "microsoft-noreply@microsoft.com"
    attachments = ["93202247364.pdf"]
    db = _session()
    code, source = resolve_message_classification(
        db,
        subject=subject,
        sender_email=sender,
        sender_name="Microsoft",
        body_preview="",
        attachment_names=attachments,
        locked_entity_kind="lieferant",
    )
    db.close()
    assert code == "supplier_invoice", (code, source)
    assert "newsletter" not in source
    assert source.startswith("term_match") or source.startswith("identity_locked")


if __name__ == "__main__":
    test_fakturownia_subject_not_newsletter()
    test_fv_invoice_number_extraction()
    test_noreply_sender_alone_is_not_newsletter()
    test_invoice_with_attachment_uses_document_terms_not_newsletter()
    print("smoke_fakturownia_invoice_mail: OK")
