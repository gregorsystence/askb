"""Smoke tests for sent-mail counterparty contract and image OCR gate."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.services.matchers.email_bool import (
    counterparty_probe_rule,
    infer_mail_direction,
    resolve_counterparty_emails,
    resolve_matching_context,
)
from app.services.ocr_fallback import should_run_vision


def test_sent_counterparty_uses_external_recipients() -> None:
    direction = infer_mail_direction(
        source_folder_path="Sent Items",
        source_folder_name="Sent Items",
        sender_email="kai@askb.eu",
        mailbox="kai@askb.eu",
    )
    assert direction == "sent"
    counterparties = resolve_counterparty_emails(
        sender_email="kai@askb.eu",
        recipient_hints=["partner@example.com", "kai@askb.eu", "cc@supplier.de"],
        mailbox="kai@askb.eu",
        direction=direction,
    )
    assert counterparties == ["partner@example.com", "cc@supplier.de"]


def test_received_counterparty_uses_sender() -> None:
    counterparties = resolve_counterparty_emails(
        sender_email="anneliesguenther@web.de",
        recipient_hints=["kai@askb.eu"],
        mailbox="kai@askb.eu",
        direction="received",
    )
    assert counterparties == ["anneliesguenther@web.de"]


def test_received_counterparty_uses_sender_only() -> None:
    counterparties = resolve_counterparty_emails(
        sender_email="rene.eisner@exentec.net",
        recipient_hints=["kai@askb.eu", "julia.machost@exentec.net"],
        mailbox="kai@askb.eu",
        direction="received",
    )
    assert counterparties == ["rene.eisner@exentec.net"]


def test_counterparty_probe_rule_tags() -> None:
    assert counterparty_probe_rule(
        sender_email="kai@askb.eu",
        recipient_hints=["client@example.com"],
        mailbox="kai@askb.eu",
        direction="sent",
    ) == "sent_recipients"
    assert counterparty_probe_rule(
        sender_email="partner@example.com",
        recipient_hints=["kai@askb.eu"],
        mailbox="kai@askb.eu",
        direction="received",
    ) == "received_sender"


def test_matching_context_prefers_persisted_recipients() -> None:
    ctx = resolve_matching_context(
        sender_email="kai@askb.eu",
        mailbox="kai@askb.eu",
        source_folder_path="Sent Items",
        matching_reasons={
            "recipient_addresses": ["client@example.com"],
            "mail_direction": "sent",
        },
    )
    assert ctx["direction"] == "sent"
    assert ctx["recipient_addresses"] == ["client@example.com"]
    assert ctx["counterparty_emails"] == ["client@example.com"]
    assert ctx["counterparty_probe_rule"] == "sent_recipients"


def test_sent_domain_match_without_attachments() -> None:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app.core.config import get_settings
    from app.services.matchers.identity_fallback import resolve_domain_identity_candidates

    engine = create_engine(get_settings().database_url)
    Session = sessionmaker(bind=engine)
    db = Session()
    try:
        candidates = resolve_domain_identity_candidates(
            db,
            probe_emails=["unknown.person@exentec.net"],
        )
        domain_hits = [c for c in candidates if c.get("source") == "domain" and c.get("kind") == "kunde"]
        assert domain_hits, "expected kunde domain match for exentec.net counterparty"
    finally:
        db.close()


def test_image_ocr_gate_runs_when_no_text() -> None:
    gate = should_run_vision(text_original="", text_german=None)
    assert gate.should_run_vision is True
    gate_with_text = should_run_vision(text_original="Rechnungskorrektur Nr. 12", text_german=None)
    assert gate_with_text.should_run_vision is False


def test_german_invoice_footer_amounts() -> None:
    from app.services.invoice_amount_extract import extract_invoice_amount_breakdown

    text = """
    Positions-Nettogewicht 164,25 kg
    Positionen netto 383,95 €
    Positionen USt. 19,00% auf 383,95 € 72,95 €
    Endsumme 456,90 €
    """
    breakdown = extract_invoice_amount_breakdown(text)
    assert breakdown.get("net") == "383.95"
    assert breakdown.get("vat") == "72.95"
    assert breakdown.get("gross") == "456.90"
    assert breakdown.get("vat_percent") == "19.00"


def main() -> None:
    test_sent_counterparty_uses_external_recipients()
    test_received_counterparty_uses_sender()
    test_received_counterparty_uses_sender_only()
    test_counterparty_probe_rule_tags()
    test_matching_context_prefers_persisted_recipients()
    test_sent_domain_match_without_attachments()
    test_german_invoice_footer_amounts()
    test_image_ocr_gate_runs_when_no_text()
    print("smoke_sent_counterparty_image_ocr: OK")


if __name__ == "__main__":
    main()
