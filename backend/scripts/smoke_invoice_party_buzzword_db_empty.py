"""Smoke: buzzword/text party enrichment when DB identity match has empty columns."""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.services.matchers.invoice_bool import (  # noqa: E402
    _enrich_recipient_after_db_match,
    _enrich_sender_after_db_match,
    _merge_empty_party_fields,
    _party_fields_have_meaningful_data,
    resolve_invoice_parties,
)


def test_meaningful_data_detects_empty_dict_with_keys() -> None:
    empty_shell = {
        "sender_company": "",
        "sender_street": None,
        "sender_plz": "",
    }
    assert not _party_fields_have_meaningful_data(empty_shell, role="sender")
    assert _party_fields_have_meaningful_data({"sender_company": "ACME Sp. z o.o."}, role="sender")


def test_merge_empty_party_fields_from_buzzword_ocr() -> None:
    db_shell = {"sender_company": "", "sender_plz": "", "sender_city": ""}
    ocr = {
        "sender_company": "Kowalski Bud",
        "sender_plz": "62-800",
        "sender_city": "Kalisz",
        "recipient_company": "ASKB GmbH",
    }
    merged = _merge_empty_party_fields(db_shell, ocr, role="sender")
    assert merged["sender_company"] == "Kowalski Bud"
    assert merged["sender_plz"] == "62-800"
    assert "recipient_company" not in merged


def test_enrich_sender_after_db_match_uses_ocr_without_entity_switch() -> None:
    db = MagicMock()
    db.get.return_value = None
    locked_id = "11111111-1111-1111-1111-111111111111"
    sender_shell = {"sender_company": "", "sender_name": ""}
    ocr = {
        "sender_company": "Firma Testowa",
        "sender_street": "ul. Polna 1",
        "sender_plz": "62-800",
        "sender_city": "Kalisz",
    }
    enriched, meta = _enrich_sender_after_db_match(
        db,
        entity_kind="subunternehmer",
        locked_entity_id=locked_id,
        sender_fields=sender_shell,
        match_meta={"reasons": ["prematch_contractor_db"], "validated": True},
        invoice_text="Sprzedawca: Firma Testowa\nul. Polna 1\n62-800 Kalisz",
        ocr_party=ocr,
        filename_hint="FS 7_P_04_2026.pdf",
    )
    assert enriched["sender_company"] == "Firma Testowa"
    assert enriched["sender_plz"] == "62-800"
    assert meta.get("buzzword_ocr_enriched") is True


def test_enrich_recipient_after_db_match_keeps_mandant_lock() -> None:
    db = MagicMock()
    mandant = SimpleNamespace(id="aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", deleted_at=None)
    recipient_shell = {
        "recipient_company": "",
        "recipient_street": "",
        "recipient_plz": "",
        "recipient_city": "",
    }
    ocr: dict[str, str] = {}

    def _fake_resolve(_db, *, invoice_text, ocr_party):  # noqa: ARG001
        other = SimpleNamespace(id="bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")
        return other, {
            "recipient_company": "ASKB GmbH",
            "recipient_plz": "63863",
            "recipient_city": "Eschau",
        }, {"validated": True, "reasons": ["company_in_invoice_text"]}

    import app.services.matchers.invoice_bool as invoice_bool

    original = invoice_bool.resolve_validated_mandant_recipient
    try:
        invoice_bool.resolve_validated_mandant_recipient = _fake_resolve
        kept, enriched, meta = _enrich_recipient_after_db_match(
            db,
            mandant=mandant,
            recipient_db=recipient_shell,
            meta={"source": "mandant_contact_recipient_email", "validated": True},
            invoice_text="Nabywca: ASKB GmbH\n63863 Eschau",
            ocr_party=ocr,
        )
    finally:
        invoice_bool.resolve_validated_mandant_recipient = original

    assert str(kept.id) == str(mandant.id)
    assert enriched["recipient_company"] == "ASKB GmbH"
    assert meta.get("text_match_skipped_mandant_lock") == "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"


def test_resolve_invoice_parties_exact_email_enriches_empty_db_sender() -> None:
    db = MagicMock()
    contractor_id = "cccccccc-cccc-cccc-cccc-cccccccccccc"
    contractor = SimpleNamespace(
        id=contractor_id,
        deleted_at=None,
        contractor_name="",
        contractor_first_name="",
        contractor_company="",
        contractor_street="",
        contractor_house_number="",
        contractor_postal_code="",
        contractor_city="",
        contractor_country="Polen",
        contractor_email="sub@test.pl",
    )
    db.get.return_value = contractor

    item = SimpleNamespace(
        mailbox="kai@askb.eu",
        sender_email="sub@test.pl",
        entity_kind="subunternehmer",
        prematch_entity_id=contractor_id,
        matching_reasons={},
    )
    ocr = {
        "sender_company": "Jan Kowalski Usługi",
        "sender_street": "ul. Leśna 5",
        "sender_plz": "62-800",
        "sender_city": "Kalisz",
    }

    import app.services.matchers.invoice_bool as invoice_bool

    original_contractor_id = invoice_bool.resolve_subcontractor_contractor_id
    original_mandant_email = invoice_bool.resolve_mandant_recipient_by_email
    try:
        invoice_bool.resolve_subcontractor_contractor_id = lambda *_a, **_k: contractor_id
        invoice_bool.resolve_mandant_recipient_by_email = lambda *_a, **_k: (
            None,
            {},
            {"source": "none"},
        )
        invoice_bool.resolve_validated_mandant_recipient = lambda *_a, **_k: (
            None,
            {},
            {"source": "none"},
        )
        result = resolve_invoice_parties(
            db,
            item=item,
            invoice_text="Sprzedawca\nJan Kowalski Usługi\nul. Leśna 5\n62-800 Kalisz",
            invoice_type="incoming",
            ocr_party=ocr,
            matching_context={"identity_source": "exact_email"},
            filename_hint="FS 7_P_04_2026.pdf",
        )
    finally:
        invoice_bool.resolve_subcontractor_contractor_id = original_contractor_id
        invoice_bool.resolve_mandant_recipient_by_email = original_mandant_email

    sender = result.get("sender_fields") or {}
    assert sender.get("sender_company") == "Jan Kowalski Usługi"
    assert sender.get("sender_plz") == "62-800"
    meta = result.get("contractor_match_meta") or {}
    assert "exact_email_db_sender_lock" in (meta.get("reasons") or [])


if __name__ == "__main__":
    test_meaningful_data_detects_empty_dict_with_keys()
    test_merge_empty_party_fields_from_buzzword_ocr()
    test_enrich_sender_after_db_match_uses_ocr_without_entity_switch()
    test_enrich_recipient_after_db_match_keeps_mandant_lock()
    test_resolve_invoice_parties_exact_email_enriches_empty_db_sender()
    print("smoke_invoice_party_buzzword_db_empty: OK")
