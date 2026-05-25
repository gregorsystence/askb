"""Smoke: duplicate exact_email disambiguation (Annelies + Wiatr regression)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models.mail_stage import MailStageItem
from app.services.matchers.email_bool import apply_identity_first_resolution
from app.services.matchers.identity_fallback import disambiguate_shared_contact_bindings, load_email_entity_bindings


def _session():
    url = open("/root/askb/backend/.env").read().split("DATABASE_URL=")[1].split("\n")[0].strip().strip('"')
    return sessionmaker(bind=create_engine(url))()


def test_annelies_disambiguation_prefers_lieferant() -> None:
    db = _session()
    bindings = load_email_entity_bindings(db, email="anneliesguenther@web.de")
    result = disambiguate_shared_contact_bindings(
        db,
        bindings=bindings,
        probe_email="anneliesguenther@web.de",
        sender_email="anneliesguenther@web.de",
        sender_name="Annelies Günther",
        subject="Übernachtung Mitarbeiter",
        body_preview="Guten Tag, anbei die Rechnung für die Übernachtung.",
        classification_hint="emailsuppliers",
    )
    assert result.winner is not None, result.reason
    assert result.apply_eligible, (result.reason, result.scored)
    entity_kind = str(result.winner.get("parent_entity_kind") or result.winner.get("kind") or "")
    assert entity_kind == "lieferant", (entity_kind, result.scored)
    db.close()


def test_annelies_identity_resolves_lieferant() -> None:
    db = _session()
    item = MailStageItem(
        sender_email="anneliesguenther@web.de",
        sender_name="Annelies Günther",
        subject="Übernachtung Mitarbeiter",
        body_preview="Guten Tag, anbei die Rechnung für die Übernachtung.",
        classification_type="emailsuppliers",
    )
    item.matching_reasons = {}
    result = apply_identity_first_resolution(
        db,
        item=item,
        sender_email=item.sender_email,
        sender_name=item.sender_name,
        subject=item.subject,
        body_preview=item.body_preview,
        signature_text=None,
        attachment_names=[],
        has_attachments=False,
    )
    assert result["state"] == "resolved", result
    assert item.entity_kind == "lieferant", item.entity_kind
    db.close()


def test_wiatr_regression_still_resolves() -> None:
    db = _session()
    item = MailStageItem(
        sender_email="rachunkowe.biuro.em@gmail.com",
        sender_name="Magdalena Ciak-Sikora",
        subject="RECHNUNG WIATR",
        classification_type="subcontractor_invoice",
    )
    item.matching_reasons = {}
    result = apply_identity_first_resolution(
        db,
        item=item,
        sender_email=item.sender_email,
        sender_name=item.sender_name,
        subject=item.subject,
        body_preview="",
        signature_text=None,
        attachment_names=["Rechnung Wiatr.pdf"],
        attachment_texts=["Jakub Wiatr NIP PL6121874787"],
    )
    assert result["state"] == "resolved", result
    assert "Wiatr" in str(item.prematch_label or "")
    db.close()


if __name__ == "__main__":
    test_annelies_disambiguation_prefers_lieferant()
    test_annelies_identity_resolves_lieferant()
    test_wiatr_regression_still_resolves()
    print("smoke_duplicate_email_disambiguation_ok")
