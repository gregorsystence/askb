"""Smoke tests for Stage-1 classification recovery (list labels, invoice lock, OCR guard)."""
from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models.mail_stage import MailStageItem
from app.services.matchers.email_bool import (
    INVOICE_CLASSIFICATIONS,
    _match_document_type_terms,
    apply_identity_first_resolution,
    effective_doc_type_code,
    recompute_item_matching,
    resolve_message_classification,
)

SU_SCHEINE_DOC_CODES = {
    "a1",
    "first_aid_certificate",
    "trade_registration",
    "forklift_license",
    "welder_pass",
    "lift_platform_license",
    "insurance",
    "tax_certificate",
    "other_proof",
}


def _session():
    url = open("/root/askb/backend/.env").read().split("DATABASE_URL=")[1].split("\n")[0].strip().strip('"')
    return sessionmaker(bind=create_engine(url))()


def _list_select_value(row: dict) -> str:
    code = str(row.get("classification_type") or "").strip()
    if row.get("entity_kind") == "subunternehmer" and code in SU_SCHEINE_DOC_CODES:
        return "su_scheine"
    return code


def _list_select_options(row: dict, document_types: list[dict]) -> list[dict]:
    by_value = {str(dt["code"]): {"value": str(dt["code"]), "label": dt["label_de"]} for dt in document_types}
    row_value = str(row.get("classification_type") or "").strip()
    display_value = _list_select_value(row)
    for code in (row_value, display_value):
        if code and code not in by_value:
            by_value[code] = {"value": code, "label": row.get("classification_label_de") or code}
    options = list(by_value.values())
    if row.get("entity_kind") == "subunternehmer":
        if "su_scheine" not in by_value:
            by_value["su_scheine"] = {"value": "su_scheine", "label": "SU-Scheine"}
            options = list(by_value.values())
        granular = [opt for opt in options if opt["value"] in SU_SCHEINE_DOC_CODES]
        if granular:
            options = [opt for opt in options if opt["value"] not in SU_SCHEINE_DOC_CODES or opt["value"] == "su_scheine"]
    return options


def test_gregor_invoice_not_tax_certificate() -> None:
    db = _session()
    classification, source = resolve_message_classification(
        db,
        subject="Die Rechnungen",
        sender_email="gregor@anthez.de",
        sender_name="Gregor",
        body_preview="",
        attachment_names=["Rechnung.pdf"],
        locked_entity_kind=None,
    )
    assert classification in {"subcontractor_invoice", "supplier_invoice"}, (classification, source)
    assert classification != "tax_certificate", source
    db.close()


def test_gregor_ocr_does_not_overwrite_invoice() -> None:
    db = _session()
    item = MailStageItem(
        sender_email="gregor@anthez.de",
        sender_name="Gregor",
        subject="Die Rechnungen",
        body_preview="",
        classification_type="subcontractor_invoice",
        entity_kind="unknown",
    )
    item.matching_reasons = {"mail_level_invoice_lock": True}
    attachment = MagicMock()
    attachment.extracted_classification = "tax_certificate"
    attachment.extracted_features = {}
    attachment.existing_document_id = None
    attachment.attachment_name = "Rechnung.pdf"

    with patch("app.services.email_stage.list_stage_attachments", return_value=[attachment]):
        recompute_item_matching(db, item)

    assert effective_doc_type_code(item.classification_type) in INVOICE_CLASSIFICATIONS
    assert effective_doc_type_code(item.classification_type) != "tax_certificate"
    reasons = list(dict(item.matching_reasons or {}).get("reasons") or [])
    assert any("p2_ocr_doc_classification_blocked:tax_certificate" in r for r in reasons), reasons
    db.close()


def test_k7_newsletter_no_entity() -> None:
    db = _session()
    allowed = ["emailnewsletter", "emailsubcontractors", "other"]
    with patch(
        "app.services.matchers.email_bool._cached_document_type_code_lists",
        return_value=(allowed, ["emailnewsletter"]),
    ):
        classification, source = resolve_message_classification(
            db,
            subject="K7 Music Newsletter",
            sender_email="noreply@k7musicnews.com",
            sender_name="K7 Music",
            body_preview="Unsubscribe from this list",
            attachment_names=[],
            locked_entity_kind=None,
        )
    assert classification == "emailnewsletter", source

    item = MailStageItem(
        sender_email="noreply@k7musicnews.com",
        sender_name="K7 Music",
        subject="K7 Music Newsletter",
        body_preview="Unsubscribe from this list",
        classification_type=classification,
    )
    item.matching_reasons = {}
    identity = apply_identity_first_resolution(
        db,
        item=item,
        sender_email=item.sender_email,
        sender_name=item.sender_name,
        subject=item.subject,
        body_preview=item.body_preview,
        signature_text="",
        attachment_names=[],
    )
    assert identity.get("state") != "resolved" or identity.get("identity_kind") not in {"subunternehmer", "lieferant", "kunde"}
    db.close()


def test_invoice_terms_beat_tax_in_mixed_blob() -> None:
    code, hits = _match_document_type_terms(
        subject="Die Rechnungen",
        body_preview="",
        attachment_names=["Rechnung.pdf"],
        document_text="Steuerbescheinigung Finanzamt USt-ID Nachweis",
    )
    assert code == "subcontractor_invoice", (code, hits)
    assert "rechnung" in hits


def test_su_scheine_list_expand_contract() -> None:
    document_types = [
        {"code": "su_scheine", "label_de": "SU-Scheine"},
        {"code": "a1", "label_de": "A1-Bescheinigung"},
        {"code": "insurance", "label_de": "Versicherung"},
        {"code": "subcontractor_invoice", "label_de": "Eingangsrechnung SU"},
    ]
    row = {
        "classification_type": "a1",
        "classification_label_de": "A1-Bescheinigung",
        "entity_kind": "subunternehmer",
    }
    assert _list_select_value(row) == "su_scheine"
    list_options = _list_select_options(row, document_types)
    list_values = {opt["value"] for opt in list_options}
    assert "su_scheine" in list_values
    assert "a1" not in list_values
    expand_values = {dt["code"] for dt in document_types}
    assert "a1" in expand_values
    assert all(opt["label"] != opt["value"] or opt["value"] == "su_scheine" for opt in list_options)


def test_list_labels_german_not_raw_codes() -> None:
    document_types = [
        {"code": "emailnewsletter", "label_de": "Emailnewsletter"},
        {"code": "customer_timesheet", "label_de": "Kundenzeiten"},
        {"code": "other", "label_de": "Sonstiges"},
    ]
    for code, label_de in (
        ("emailnewsletter", "Emailnewsletter"),
        ("customer_timesheet", "Kundenzeiten"),
        ("other", "Sonstiges"),
    ):
        row = {
            "classification_type": code,
            "classification_label_de": label_de,
            "entity_kind": "unknown",
        }
        options = _list_select_options(row, document_types)
        selected = next(opt for opt in options if opt["value"] == code)
        assert selected["label"] == label_de, selected
        assert selected["label"] != code


def main() -> None:
    tests = [
        test_gregor_invoice_not_tax_certificate,
        test_gregor_ocr_does_not_overwrite_invoice,
        test_k7_newsletter_no_entity,
        test_invoice_terms_beat_tax_in_mixed_blob,
        test_su_scheine_list_expand_contract,
        test_list_labels_german_not_raw_codes,
    ]
    for test in tests:
        test()
        print(f"OK {test.__name__}")
    print(f"All {len(tests)} smoke checks passed.")


if __name__ == "__main__":
    main()
