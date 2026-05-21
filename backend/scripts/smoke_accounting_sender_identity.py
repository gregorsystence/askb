"""Smoke tests for duplicate-contact email edge resolver."""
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
    apply_post_classification_matching,
    choose_identity_candidate,
    resolve_identity_candidates,
)
from app.services.matchers.identity_edge_resolver import (
    DUPLICATE_CONTACT_NEEDS_REVIEW,
    DUPLICATE_CONTACT_RESOLVED,
    detect_duplicate_email_context,
    resolve_duplicate_email_identity,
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
    best, conflict = choose_identity_candidate(candidates)
    assert not conflict, candidates
    assert best is not None
    assert "Kula" in str(best.get("label") or "")

    duplicate = detect_duplicate_email_context(db, sender_email="biuro.gargala@wp.pl")
    assert duplicate is None
    db.close()


def test_biuro_em_wiatr_conflict_then_edge_resolves() -> None:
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
    assert identity_result["state"] == "conflict"

    applied = apply_post_classification_matching(
        db,
        item=item,
        classification="subcontractor_invoice",
        identity_result=identity_result,
        subject=item.subject,
        attachment_names=["Rechnung Wiatr 01-2026.pdf"],
    )
    assert applied is True
    assert item.prematch_entity_id is not None
    assert "Wiatr" in str(item.prematch_label or "")
    assert item.prematch_reason == DUPLICATE_CONTACT_NEEDS_REVIEW
    assert item.matching_status == "needs_review"
    db.close()


def test_biuro_em_paralusz_edge_resolves() -> None:
    db = _session()
    duplicate = detect_duplicate_email_context(db, sender_email="rachunkowe.biuro.em@gmail.com")
    assert duplicate is not None
    assert duplicate.contact_binding_count >= 2
    assert duplicate.distinct_entity_count >= 2

    edge = resolve_duplicate_email_identity(
        db,
        context=duplicate,
        subject="RECHNUNG PARALUSZ",
        body_preview="",
        attachment_names=["Rechnung Paralusz 02-2026.pdf"],
        classification="subcontractor_invoice",
    )
    assert edge is not None
    assert "Paralusz" in edge.label
    db.close()


def test_negative_direct_sender_inactive() -> None:
    db = _session()
    duplicate = detect_duplicate_email_context(db, sender_email="billing@example.com")
    assert duplicate is None
    db.close()


def test_ambiguous_shared_mail_without_token_stays_unresolved() -> None:
    db = _session()
    duplicate = detect_duplicate_email_context(db, sender_email="rachunkowe.biuro.em@gmail.com")
    assert duplicate is not None
    edge = resolve_duplicate_email_identity(
        db,
        context=duplicate,
        subject="Rechnung Januar",
        body_preview="Anbei die Unterlagen.",
        attachment_names=["Rechnung.pdf"],
        classification="subcontractor_invoice",
    )
    assert edge is None
    db.close()


def test_wilczewski_typo_email_resolves() -> None:
    db = _session()
    item = _blank_item(
        sender_email="lukaszwilczewski81@gmail.com",
        sender_name="Lukasz Wilczewski",
        subject="Rechnung Wilczewski woche 6/7",
    )
    identity_result = apply_identity_first_resolution(
        db,
        item=item,
        sender_email=item.sender_email,
        sender_name=item.sender_name,
        subject=item.subject,
        body_preview=item.body_preview,
        signature_text=None,
        attachment_names=["Rechnung Wilczewski.pdf"],
    )
    assert identity_result["state"] == "resolved", identity_result
    assert "Wilczewski" in str(item.prematch_label or "")
    assert "near_email" in str(item.prematch_reason or "")
    db.close()


def test_baeumel_duplicate_contact_resolves_to_su() -> None:
    db = _session()
    duplicate = detect_duplicate_email_context(db, sender_email="Thomas_Baeumel@web.de")
    assert duplicate is not None
    assert duplicate.distinct_entity_count >= 2

    item = _blank_item(
        sender_email="Thomas_Baeumel@web.de",
        sender_name="Thomas Bäumel",
        subject="Rechnung",
        classification_type="subcontractor_invoice",
    )
    identity_result = apply_identity_first_resolution(
        db,
        item=item,
        sender_email=item.sender_email,
        sender_name=item.sender_name,
        subject=item.subject,
        body_preview=item.body_preview,
        signature_text=None,
        attachment_names=["ASKB 25-2025.pdf"],
    )
    assert identity_result["state"] == "conflict", identity_result

    applied = apply_post_classification_matching(
        db,
        item=item,
        classification="subcontractor_invoice",
        identity_result=identity_result,
        subject=item.subject,
        attachment_names=["ASKB 25-2025.pdf"],
    )
    assert applied is True
    assert "Bäumel" in str(item.prematch_label or "")
    assert item.prematch_reason == DUPLICATE_CONTACT_RESOLVED
    assert item.matching_status == "matched"
    db.close()


def test_invoice_nr_rechnung_nr_hyphen() -> None:
    from app.services.matchers.invoice_bool import extract_invoice_number_hint

    db = _session()
    assert extract_invoice_number_hint("Rechnung-Nr.: 25/2025", db=db) == "25/2025"
    db.close()


def test_jaceksol10_resolves_via_exact_or_edge() -> None:
    db = _session()
    subject = "Pd: Faktura numer 1/10/2025 / Rechnung Nummer 1/10/2025"
    item = _blank_item(
        sender_email="jaceksol10@wp.pl",
        subject=subject,
        classification_type="subcontractor_invoice",
    )
    identity_result = apply_identity_first_resolution(
        db,
        item=item,
        sender_email=item.sender_email,
        sender_name="",
        subject=item.subject,
        body_preview=item.body_preview,
        signature_text=None,
        attachment_names=["Faktura.pdf"],
    )
    assert identity_result["state"] in {"resolved", "conflict"}, identity_result
    if identity_result["state"] != "resolved":
        applied = apply_post_classification_matching(
            db,
            item=item,
            classification="subcontractor_invoice",
            identity_result=identity_result,
            subject=item.subject,
            attachment_names=["Faktura.pdf"],
        )
        assert applied is True, item.prematch_reason
    assert "Soloniewicz" in str(item.prematch_label or "")
    db.close()


def main() -> None:
    test_gargala_resolves_without_conflict()
    test_biuro_em_wiatr_conflict_then_edge_resolves()
    test_biuro_em_paralusz_edge_resolves()
    test_negative_direct_sender_inactive()
    test_ambiguous_shared_mail_without_token_stays_unresolved()
    test_wilczewski_typo_email_resolves()
    test_baeumel_duplicate_contact_resolves_to_su()
    test_invoice_nr_rechnung_nr_hyphen()
    test_jaceksol10_resolves_via_exact_or_edge()
    print("smoke_accounting_sender_identity_ok")


if __name__ == "__main__":
    main()
