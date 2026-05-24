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
    assert identity_result["state"] in {"conflict", "review", "none"}
    db.close()


def test_biuro_em_paralusz_fallback_resolves() -> None:
    db = _session()
    edge = fallback_duplicate_email(
        db,
        probe_email="rachunkowe.biuro.em@gmail.com",
        classification="subcontractor_invoice",
        subject="RECHNUNG PARALUSZ",
        body_preview="",
        attachment_names=["Rechnung Paralusz 02-2026.pdf"],
    )
    assert edge is not None
    assert "Paralusz" in str(edge.suggested_entity_label or edge.candidates[0].get("label") or "")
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


def main() -> None:
    test_gargala_resolves_without_conflict()
    test_biuro_em_duplicate_bindings_detected()
    test_biuro_em_wiatr_fallback_suggestion()
    test_biuro_em_paralusz_fallback_resolves()
    test_subiekt123_bogdan_subject_override()
    test_negative_direct_sender_inactive()
    test_goia_exact_email_p1()
    test_grabecki_exact_email_p1()
    print("smoke_accounting_sender_identity_ok")


if __name__ == "__main__":
    main()
