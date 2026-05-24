"""Smoke tests for duplicate-contact email fallback."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models.mail_stage import MailStageItem
from app.services.matchers.email_bool import (
    apply_identity_first_resolution,
    pick_p1_identity_candidate,
    resolve_identity_candidates,
)
from app.services.matchers.identity_fallback import (
    detect_duplicate_email_bindings,
    disambiguate_shared_contact_bindings,
    fallback_duplicate_email,
    load_email_entity_bindings,
)


def _session():
    url = open("/root/askb/backend/.env").read().split("DATABASE_URL=")[1].split("\n")[0].strip().strip('"')
    return sessionmaker(bind=create_engine(url))()


def _blank_item(**kwargs) -> MailStageItem:
    item = MailStageItem(
        sender_email=kwargs.get("sender_email"),
        sender_name=kwargs.get("sender_name"),
        subject=kwargs.get("subject"),
        body_preview=kwargs.get("body_preview", ""),
        classification_type=kwargs.get("classification_type", "subcontractor_invoice"),
    )
    item.matching_reasons = {}
    return item


def test_gargala_resolves_without_conflict() -> None:
    db = _session()
    candidates = resolve_identity_candidates(
        db,
        sender_email="biuro.gargala@wp.pl",
        sender_name="Biuro Gargala",
        subject="Faktura - MACIEJ KULA",
        body_preview="",
        signature_text="",
        attachment_names=["Faktura 5-2026 - ASKB ANLEGENSERVICE Kai Bischoff.pdf"],
    )
    best, conflict = pick_p1_identity_candidate(candidates)
    assert not conflict, candidates
    assert best is not None
    assert "Kula" in str(best.get("label") or "")

    bindings = load_email_entity_bindings(db, email="biuro.gargala@wp.pl")
    assert not detect_duplicate_email_bindings(bindings)
    db.close()


def test_biuro_em_duplicate_bindings_detected() -> None:
    db = _session()
    bindings = load_email_entity_bindings(db, email="rachunkowe.biuro.em@gmail.com")
    assert detect_duplicate_email_bindings(bindings)
    db.close()


def test_biuro_em_wiatr_fallback_suggestion() -> None:
    db = _session()
    item = _blank_item(
        sender_email="rachunkowe.biuro.em@gmail.com",
        sender_name="Magdalena Ciak-Sikora",
        subject="RECHNUNG WIATR",
        attachment_names=["Rechnung Wiatr 01-2026.pdf"],
    )
    identity_result = apply_identity_first_resolution(
        db,
        item=item,
        sender_email=item.sender_email,
        sender_name=item.sender_name,
        subject=item.subject,
        body_preview=item.body_preview,
        signature_text=None,
        attachment_names=["Rechnung Wiatr 01-2026.pdf"],
    )
    assert identity_result["state"] == "resolved", identity_result
    assert item.entity_kind == "subunternehmer"
    assert "Wiatr" in str(item.prematch_label or "")
    db.close()


def test_biuro_em_wiatr_with_ocr_text() -> None:
    db = _session()
    item = _blank_item(
        sender_email="rachunkowe.biuro.em@gmail.com",
        sender_name="Magdalena Ciak-Sikora",
        subject="RECHNUNG",
        attachment_names=["invoice.pdf"],
    )
    identity_result = apply_identity_first_resolution(
        db,
        item=item,
        sender_email=item.sender_email,
        sender_name=item.sender_name,
        subject=item.subject,
        body_preview=item.body_preview,
        signature_text=None,
        attachment_names=["invoice.pdf"],
        attachment_texts=["Jakub Wiatr NIP PL6121874787 Rechnung"],
    )
    assert identity_result["state"] == "resolved", identity_result
    assert "Wiatr" in str(item.prematch_label or "")
    db.close()


def test_biuro_em_paralusz_resolves() -> None:
    db = _session()
    item = _blank_item(
        sender_email="rachunkowe.biuro.em@gmail.com",
        sender_name="Magdalena Ciak-Sikora",
        subject="RECHNUNG PARALUSZ",
        attachment_names=["Rechnung Paralusz 02-2026.pdf"],
    )
    identity_result = apply_identity_first_resolution(
        db,
        item=item,
        sender_email=item.sender_email,
        sender_name=item.sender_name,
        subject=item.subject,
        body_preview=item.body_preview,
        signature_text=None,
        attachment_names=["Rechnung Paralusz 02-2026.pdf"],
    )
    assert identity_result["state"] == "resolved", identity_result
    assert "Paralusz" in str(item.prematch_label or "")
    db.close()


def test_negative_direct_sender_inactive() -> None:
    db = _session()
    bindings = load_email_entity_bindings(db, email="billing@example.com")
    assert not detect_duplicate_email_bindings(bindings)
    db.close()


def test_goia_exact_email_p1() -> None:
    db = _session()
    candidates = resolve_identity_candidates(
        db,
        sender_email="ramona.goia@exentec.net",
        sender_name="Goia, Ramona",
        subject="NDA",
        body_preview="",
        signature_text="",
        attachment_names=["nda.pdf"],
    )
    assert candidates
    assert candidates[0]["source"] == "exact_email"
    db.close()


def test_grabecki_exact_email_p1() -> None:
    db = _session()
    candidates = resolve_identity_candidates(
        db,
        sender_email="anjagrabecki@web.de",
        sender_name="Grabecki",
        subject="Vertrag",
        body_preview="",
        signature_text="",
        attachment_names=["vertrag.pdf"],
    )
    assert any(c.get("kind") == "lieferant" for c in candidates)
    db.close()


def test_subiekt123_bogdan_subject_override() -> None:
    db = _session()
    subject = "Dokument FS 7/2026 od Bogdan Baran WIKPLAST"
    item = _blank_item(
        sender_email="no-reply@subiekt123.pl",
        sender_name="Subiekt 123",
        subject=subject,
        attachment_names=["FS_7_2026.pdf"],
    )
    result = apply_identity_first_resolution(
        db,
        item=item,
        sender_email=item.sender_email,
        sender_name=item.sender_name,
        subject=subject,
        body_preview="",
        signature_text=None,
        attachment_names=["FS_7_2026.pdf"],
    )
    assert result["state"] == "resolved"
    assert "Baran" in str(item.prematch_label or "")
    assert str(item.prematch_entity_id) != "a962ce22-5ec5-4b9c-beea-b2a2f3d4596b"
    contact_label = str(item.matching_reasons.get("prematch_contact_label") or "")
    assert "Bogdan" in contact_label or "Baran" in contact_label
    db.close()


def test_cross_role_classification_filter() -> None:
    """Fall C: classification_hint limits pool to subunternehmer when invoice type known."""
    db = _session()
    bindings = load_email_entity_bindings(db, email="rachunkowe.biuro.em@gmail.com")
    if len({b.get("parent_entity_id") or b.get("entity_id") for b in bindings}) < 2:
        db.close()
        return
    invoice_pick = disambiguate_shared_contact_bindings(
        db,
        bindings=bindings,
        probe_email="rachunkowe.biuro.em@gmail.com",
        subject="RECHNUNG WIATR",
        body_preview="",
        attachment_names=["Rechnung Wiatr 01-2026.pdf"],
        classification_hint="subcontractor_invoice",
    )
    assert invoice_pick.winner is not None
    assert str(invoice_pick.winner.get("parent_entity_kind") or invoice_pick.winner.get("kind") or "") in {
        "subunternehmer",
        "subunternehmerkontakt",
    }
    db.close()


def test_danuta_multi_mandant_disambiguation() -> None:
    """Fall B: shared Steuerbüro email resolves mandant when company name is in subject."""
    db = _session()
    bindings = [
        {
            "kind": "mandantkontakt",
            "entity_id": "c1",
            "parent_entity_kind": "mandant",
            "parent_entity_id": "m1",
            "label": "Danuta, Steuer",
            "identity_match_basis": {
                "entity": {"kind": "mandant", "id": "m1", "company_name": "ASKB Deutschland GmbH"},
                "contact": {"first_name": "Danuta", "last_name": "Steuer"},
            },
        },
        {
            "kind": "mandantkontakt",
            "entity_id": "c2",
            "parent_entity_kind": "mandant",
            "parent_entity_id": "m2",
            "label": "Danuta, Steuer",
            "identity_match_basis": {
                "entity": {"kind": "mandant", "id": "m2", "company_name": "ATA Services GmbH"},
                "contact": {"first_name": "Danuta", "last_name": "Steuer"},
            },
        },
    ]
    result = disambiguate_shared_contact_bindings(
        db,
        bindings=bindings,
        probe_email="steuerbuero@example.com",
        subject="Unterlagen ASKB Deutschland",
        body_preview="",
        attachment_names=[],
    )
    assert result.apply_eligible, result.scored
    assert result.winner is not None
    assert str(result.winner.get("parent_entity_id") or "") == "m1"
    db.close()


def test_baumel_cross_role_classification_filter() -> None:
    """Fall C: invoice classification keeps subunternehmer binding over mandant contact."""
    db = _session()
    bindings = [
        {
            "kind": "mandantkontakt",
            "entity_id": "mc1",
            "parent_entity_kind": "mandant",
            "parent_entity_id": "mand1",
            "label": "Bäumel, Thomas",
            "identity_match_basis": {
                "entity": {"kind": "mandant", "id": "mand1", "company_name": "ASKB Deutschland GmbH"},
                "contact": {"first_name": "Thomas", "last_name": "Bäumel"},
            },
        },
        {
            "kind": "subunternehmerkontakt",
            "entity_id": "sc1",
            "parent_entity_kind": "subunternehmer",
            "parent_entity_id": "su1",
            "label": "Bäumel, Thomas",
            "identity_match_basis": {
                "entity": {
                    "kind": "subunternehmer",
                    "id": "su1",
                    "contractor_name": "Bäumel",
                    "contractor_first_name": "Thomas",
                },
                "contact": {"first_name": "Thomas", "last_name": "Bäumel"},
            },
        },
    ]
    result = disambiguate_shared_contact_bindings(
        db,
        bindings=bindings,
        probe_email="thomas.baumel@example.com",
        subject="Rechnung Bäumel",
        body_preview="",
        attachment_names=["Rechnung_Baeumel.pdf"],
        classification_hint="subcontractor_invoice",
    )
    assert result.apply_eligible, result.scored
    assert result.winner is not None
    assert str(result.winner.get("parent_entity_kind") or result.winner.get("kind") or "") in {
        "subunternehmer",
        "subunternehmerkontakt",
    }
    db.close()


def main() -> None:
    test_gargala_resolves_without_conflict()
    test_biuro_em_duplicate_bindings_detected()
    test_biuro_em_wiatr_fallback_suggestion()
    test_biuro_em_wiatr_with_ocr_text()
    test_biuro_em_paralusz_resolves()
    test_cross_role_classification_filter()
    test_danuta_multi_mandant_disambiguation()
    test_baumel_cross_role_classification_filter()
    test_subiekt123_bogdan_subject_override()
    test_negative_direct_sender_inactive()
    test_goia_exact_email_p1()
    test_grabecki_exact_email_p1()
    print("smoke_accounting_sender_identity_ok")


if __name__ == "__main__":
    main()
