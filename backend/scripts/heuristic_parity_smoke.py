#!/usr/bin/env python3
"""Parity smoke: legacy classify_mail_heuristic vs DB mirror stub.

Golden cases cover each term_catalog doc_type (HM-TC-01..17). Exits non-zero on mismatch.

Run:
  cd backend && ./.venv/bin/python scripts/heuristic_parity_smoke.py
"""
from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.db import SessionLocal
from app.services.doc_type_registry import normalize_doc_type_code
from app.services.matchers.classification_validate import validate_classification_candidate
from app.services.matchers.doc_type_buzzwords import match_doc_type_from_buzzwords
from app.services.matchers.email_bool import classify_mail_heuristic, effective_doc_type_code
from app.services.matchers.rule_engine import apply_matching_rules
from scripts.migrate_term_catalog_to_buzzwords import TERM_CATALOG

# Golden positive snippet per HM-TC code (subject/body/filename combined in haystack).
GOLDEN_CASES: list[dict[str, Any]] = [
    {"id": "HM-TC-01", "expected": "a1", "subject": "Formular A1", "document_text": "A1-Bescheinigung Sozialversicherung"},
    {"id": "HM-TC-02", "expected": "first_aid_certificate", "subject": "Ersthelfer", "document_text": "First aid certificate"},
    {"id": "HM-TC-03", "expected": "trade_registration", "subject": "Gewerbeanmeldung", "document_text": "Handelsregister Eintrag"},
    {"id": "HM-TC-04", "expected": "tax_certificate", "subject": "Steuerbescheinigung", "document_text": "Freistellungsbescheinigung §13b Finanzamt"},
    {"id": "HM-TC-05", "expected": "insurance", "subject": "Versicherung", "document_text": "Haftpflicht Versicherungsbestätigung"},
    {"id": "HM-TC-06", "expected": "forklift_license", "subject": "Staplerschein", "document_text": "Gabelstapler Prüfung"},
    {"id": "HM-TC-07", "expected": "lift_platform_license", "subject": "Hebebühne", "document_text": "Hubarbeitsbühne Schein podest ruchomy"},
    {"id": "HM-TC-08", "expected": "welder_pass", "subject": "Schweisserpass", "document_text": "Spawacz welding certificate"},
    {"id": "HM-TC-09", "expected": "contract", "subject": "Rahmenvertrag", "document_text": "Vertrag zwischen Parteien"},
    {"id": "HM-TC-10", "expected": "customer_timesheet", "subject": "Customer timesheet", "document_text": "Kunde Stunden KW 12"},
    {"id": "HM-TC-11", "expected": "subcontractor_timesheet", "subject": "Stundenzettel", "document_text": "Godziny pracy 40h"},
    {
        "id": "HM-TC-12",
        "expected": "subcontractor_invoice",
        "subject": "Faktura nr 12/2026",
        "sender": "billing@example.pl",
        "document_text": "Sprzedawca NIP Rechnung Razem",
    },
    {"id": "HM-TC-13", "expected": "purchase_order", "subject": "Bestellung PO-2026", "document_text": "Purchase order Auftrag"},
    {"id": "HM-TC-14", "expected": "bank_statement", "subject": "Kontoauszug", "document_text": "Kontoumsätze Januar Saldo"},
    {
        "id": "HM-TC-15",
        "expected": "order_attachment",
        "subject": "Anhang zur Bestellung",
        "document_text": "attachment order Positionsliste Anlage",
        "attachment_names": ["attachment_order.pdf"],
    },
    {
        "id": "HM-TC-16",
        "expected": "contract_attachment",
        "subject": "Anhang Vertrag",
        "document_text": "anhang vertrag vertrag anhang attachment contract Anlage",
        "attachment_names": ["vertrag_anhang.pdf"],
    },
    {"id": "HM-TC-17", "expected": "construction_plan", "subject": "Baustellenplan", "document_text": "Bauplan construction plan"},
    {"id": "HM-TC-18", "expected": "su_scheine", "subject": "SU-Schein Paket", "document_text": "Subunternehmer Schein su-schein"},
]

_INVOICE_ALIASES = frozenset({"subcontractor_invoice", "supplier_invoice", "invoice", "incoming_invoice"})


def _codes_equivalent(expected: str, got: str | None) -> bool:
    exp = normalize_doc_type_code(expected)
    act = normalize_doc_type_code(got or "")
    if not act:
        return False
    if exp == act:
        return True
    if exp in _INVOICE_ALIASES and act in _INVOICE_ALIASES:
        return True
    if exp == "a1" and act in {"a1", "a1_certificate"}:
        return True
    if exp in {"contract_attachment", "contract"} and act in {"contract_attachment", "contract"}:
        return True
    return False


def _build_haystack(*, subject: str | None, sender: str | None, attachment_names: list[str], document_text: str | None) -> str:
    return " ".join([subject or "", sender or "", document_text or "", " ".join(attachment_names or [])]).lower()


def _evaluate_fallback_mirror_stub(haystack: str, sender: str | None) -> str | None:
    """Evaluate HM-FB mirror conditions without DB (static stub aligned with FALLBACK_RULES)."""
    sender_l = (sender or "").strip().lower()
    sender_domain = sender_l.split("@")[-1] if "@" in sender_l else sender_l
    polish_domains = {"wp.pl", "onet.pl", "interia.pl", "o2.pl", "gazeta.pl", "op.pl", "tlen.pl", "vp.pl", "wp.eu"}
    is_polish_sender = sender_domain.endswith(".pl") or sender_domain in polish_domains

    a1_terms = (
        "formular a1", "a1-bescheinigung", "a1 bescheinigung", "formularz a1",
        "zaświadczenie a1", "zaswiadczenie a1", "certificate a1",
    )
    if any(k in haystack for k in a1_terms) or re.search(r"\ba1\b", haystack):
        validated, _ = validate_classification_candidate("a1", text=haystack)
        if validated:
            return validated
    if any(k in haystack for k in ("ersthelfer", "first aid", "pierwsza pomoc", "pierwszej pomocy")):
        return "first_aid_certificate"
    if any(k in haystack for k in ("gewerbeanmeldung", "dzialalnosc gospodarcza", "trade registration")):
        return "trade_registration"
    if any(k in haystack for k in ("rechnung", "invoice", "faktura", "fv/", "fv ")):
        if any(k in haystack for k in ("subunternehmer", "su")):
            return "subcontractor_invoice"
        if is_polish_sender or any(k in haystack for k in ("faktura", "sprzedawca", "nabywca", "nip", "rachunek")):
            return "subcontractor_invoice"
        return "supplier_invoice"
    if any(k in haystack for k in (
        "steuerbescheinigung", "steuerbescheid", "steuerschuldnerschaft", "freistellungsbescheinigung",
        "bescheinigung in steuersachen", "umsatzsteuer-identifikationsnummer", "ust-id", "steuer-id",
        "identifikationsnummer aktiviert", "finanzamt", "urzad skarbowy", "§13b", "§ 13b",
    )):
        return "tax_certificate"
    if any(k in haystack for k in ("versicherung", "insurance", "oc polisa", "polisa")):
        return "insurance"
    if any(k in haystack for k in ("staplerschein", "forklift", "wozek widlowy")):
        return "forklift_license"
    if any(k in haystack for k in (
        "hubarbeitsbühne", "hubarbeitsbuehne", "hebebühne", "hebebuehne", "arbeitsbühne",
        "arbeitsbuehne", "lift platform", "podest ruchomy",
    )):
        return "lift_platform_license"
    if any(k in haystack for k in ("schweisserpass", "schweißerpass", "schweisser", "schweißer", "spawacz", "welding certificate")):
        return "welder_pass"
    if any(k in haystack for k in ("vertrag", "verträge", "contract", "rahmenvertrag")):
        return "contract"
    if any(k in haystack for k in ("stundenzettel", "timesheet", "hours", "godziny")):
        if any(k in haystack for k in ("kunde", "customer")):
            return "customer_timesheet"
        return "subcontractor_timesheet"
    if any(k in haystack for k in ("kontoauszug", "kontoumsätze", "kontoumsaetze", "bank statement")):
        return "bank_statement"
    if any(k in haystack for k in ("bestellung", "purchase order", "po-", "auftrag")):
        return "purchase_order"
    return None


def classify_mail_db_mirror_stub(
    db,
    *,
    subject: str | None,
    sender: str | None,
    body_preview: str | None,
    attachment_names: list[str] | None,
    document_text: str | None,
) -> str:
    """DB mirror stub: buzzwords -> term_catalog TERM_CATALOG -> matching_rules -> fallback stub."""
    names = list(attachment_names or [])
    doc_blob = " ".join(x for x in [document_text or "", body_preview or ""] if x).strip()
    mail_blob = " ".join([subject or "", body_preview or "", " ".join(names)]).lower()
    full_blob = _build_haystack(subject=subject, sender=sender, attachment_names=names, document_text=document_text or body_preview)

    if db is not None and doc_blob:
        buzz_code, buzz_hits = match_doc_type_from_buzzwords(db, doc_blob)
        if buzz_code:
            validated, _ = validate_classification_candidate(buzz_code, text=doc_blob, matched_terms=buzz_hits)
            if validated:
                return normalize_doc_type_code(validated)

    best_code: str | None = None
    best_hits: list[str] = []
    blob = " ".join([subject or "", body_preview or "", document_text or "", " ".join(names)]).lower()
    for code, terms in TERM_CATALOG:
        hits = [term for term in terms if term in blob]
        if hits and len(hits) > len(best_hits):
            best_code = code
            best_hits = hits
    validation_blob = doc_blob or blob
    if best_code and validation_blob:
        validated, _ = validate_classification_candidate(best_code, text=validation_blob, matched_terms=best_hits)
        best_code = validated
    if best_code:
        return normalize_doc_type_code(best_code)

    if db is not None:
        rule_hit = apply_matching_rules(
            db,
            context={
                "subject": subject or "",
                "sender_email": sender or "",
                "body_preview": body_preview or "",
                "document_text": document_text or "",
                "has_attachments": bool(names),
                "haystack": full_blob,
            },
        )
        if rule_hit and rule_hit.get("doc_type_code"):
            code = normalize_doc_type_code(str(rule_hit["doc_type_code"]))
            if rule_hit.get("validate"):
                validated, _ = validate_classification_candidate(code, text=full_blob)
                if validated:
                    return normalize_doc_type_code(validated)
            return code

    fallback = _evaluate_fallback_mirror_stub(full_blob, sender)
    if fallback:
        return normalize_doc_type_code(fallback)

    if "rechnung" in mail_blob or "invoice" in mail_blob or "faktura" in mail_blob:
        return "subcontractor_invoice" if (sender or "").endswith(".pl") else "supplier_invoice"
    return "other"


def _term_catalog_coverage() -> None:
    catalog_codes = {code for code, _ in TERM_CATALOG}
    golden_codes = {normalize_doc_type_code(case["expected"]) for case in GOLDEN_CASES}
    missing = sorted(catalog_codes - golden_codes)
    if missing:
        raise SystemExit(f"golden cases missing term_catalog codes: {missing}")


def main() -> int:
    _term_catalog_coverage()
    db = SessionLocal()
    failed: list[str] = []
    passed = 0
    try:
        for case in GOLDEN_CASES:
            subject = case.get("subject")
            sender = case.get("sender", "test@example.com")
            body = case.get("body_preview", case.get("document_text"))
            doc_text = case.get("document_text", body)
            names = list(case.get("attachment_names") or [])

            legacy = effective_doc_type_code(
                classify_mail_heuristic(
                    subject=subject,
                    sender=sender,
                    body_preview=body,
                    attachment_names=names,
                    document_text=doc_text,
                    db=db,
                )
            )
            mirror = classify_mail_db_mirror_stub(
                db,
                subject=subject,
                sender=sender,
                body_preview=body,
                attachment_names=names,
                document_text=doc_text,
            )
            expected = normalize_doc_type_code(case["expected"])
            legacy_ok = _codes_equivalent(expected, legacy)
            parity_ok = _codes_equivalent(legacy, mirror)

            if legacy_ok and parity_ok:
                passed += 1
                print(f"OK  {case['id']}: legacy={legacy} mirror={mirror}")
            else:
                failed.append(
                    f"{case['id']}: expected={expected} legacy={legacy} mirror={mirror} "
                    f"(legacy_ok={legacy_ok} parity_ok={parity_ok})"
                )
                print(f"FAIL {case['id']}: expected={expected} legacy={legacy} mirror={mirror}")
    finally:
        db.close()

    print(f"\nheuristic_parity_smoke: {passed}/{len(GOLDEN_CASES)} passed")
    if failed:
        for line in failed:
            print(f"  - {line}")
        return 1
    print("heuristic_parity_smoke: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
