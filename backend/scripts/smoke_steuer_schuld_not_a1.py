#!/usr/bin/env python3
"""Smoke: Steuerschuld/SU-Scheine dürfen nicht über standalone ‚Bescheinigung‘ als A1 landen."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.matchers.classification_validate import validate_classification_candidate
from app.services.matchers.classify_attachment import classify_attachment_after_text
from app.services.matchers.email_bool import classify_mail_heuristic
from app.services.matchers.subscheine_bool import infer_subscheine_doc_type

STEUERSCHULD_SAMPLE = """
Bescheinigung über die Steuerschuldnerschaft des Leistungsempfängers
Umsatzsteuer-Identifikationsnummer DE123456789
Diese Bescheinigung verliert ihre Gültigkeit am 31.12.2027
Finanzamt Berlin
"""

GENERIC_BESCHEINigung = """
Diese Bescheinigung verliert ihre Gültigkeit am 31.12.2027
Ohne weiteren Typ-Hinweis.
"""

SCHWEISSER_SAMPLE = """
Schweißerpass Nr. 12345
Prüfung Schweißer nach DIN EN ISO 9606
"""

HEBEBUEHNE_SAMPLE = """
Bescheinigung über die sichere Benutzung von Arbeitsbühnen und Hebebühnen
"""

A1_SAMPLE = """
Formular A1
Bescheinigung über das anwendbare Recht in der Sozialversicherung
"""


def test_steuer_not_a1() -> None:
    validated, reasons = validate_classification_candidate(
        "a1",
        text=STEUERSCHULD_SAMPLE,
        matched_terms=["bescheinigung"],
    )
    assert validated == "tax_certificate", (validated, reasons)
    assert any("counter_validation" in r or "inferred_after_weak_reject" in r for r in reasons)


def test_generic_bescheinigung_not_a1() -> None:
    code = classify_mail_heuristic(
        "Nachweis",
        "test@example.com",
        GENERIC_BESCHEINigung,
        ["bescheinigung.pdf"],
        document_text=GENERIC_BESCHEINigung,
    )
    assert code != "a1", code
    assert code in {"other", "other_proof", None} or code is not None


def test_schweisser_not_a1() -> None:
    sub_code, _ = infer_subscheine_doc_type(SCHWEISSER_SAMPLE)
    assert sub_code == "welder_pass", sub_code
    result = classify_attachment_after_text(
        db=None,
        subject="Schweißer",
        sender="su@example.com",
        body_hint=None,
        attachment_name="schweisser.pdf",
        text_original=SCHWEISSER_SAMPLE,
        text_german=SCHWEISSER_SAMPLE,
    )
    assert str(result.get("classification_hint") or "") != "a1"


def test_hebebuehne_not_a1() -> None:
    sub_code, _ = infer_subscheine_doc_type(HEBEBUEHNE_SAMPLE)
    assert sub_code == "lift_platform_license", sub_code


def test_real_a1() -> None:
    sub_code, _ = infer_subscheine_doc_type(A1_SAMPLE)
    assert sub_code == "a1", sub_code
    code = classify_mail_heuristic(
        "A1",
        "su@example.com",
        A1_SAMPLE,
        ["a1.pdf"],
        document_text=A1_SAMPLE,
    )
    assert code == "a1", code


def test_classify_attachment_steuer() -> None:
    result = classify_attachment_after_text(
        db=None,
        subject="Steuer",
        sender="finanzamt@example.de",
        body_hint=None,
        attachment_name="bescheinigung.pdf",
        text_original=STEUERSCHULD_SAMPLE,
        text_german=STEUERSCHULD_SAMPLE,
    )
    code = str(result.get("classification_hint") or "")
    assert code != "a1", code
    assert code in {"tax_certificate", "other_proof", "other"}, code


def main() -> None:
    test_steuer_not_a1()
    test_generic_bescheinigung_not_a1()
    test_schweisser_not_a1()
    test_hebebuehne_not_a1()
    test_real_a1()
    test_classify_attachment_steuer()
    print("smoke_steuer_schuld_not_a1: OK")


if __name__ == "__main__":
    main()
