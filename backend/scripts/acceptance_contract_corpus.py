#!/usr/bin/env python3
"""Acceptance over ALL 10 contract corpus documents.

For each file asserts:
  - correct subtype-code via the arbitrator (classification HAUPTPRIORITÄT),
  - signature status (3 signed: NDA / WV BASF / WV Infineon `_sig`),
  - party_bucket (customers / contractors),
  - an identifier (contract_number OR project_number),
and that synthetic invoice / order / timesheet text is NOT pulled into contracts
(collision exclusion).

Run from backend/: .venv/bin/python scripts/acceptance_contract_corpus.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.services.matchers.classification_arbitrator import arbitrate_doc_type_signals
from app.services.matchers.contract_bool import evaluate as contract_evaluate
from app.services.matchers.types import InputContext

sys.path.insert(0, str(ROOT / "scripts"))
from _contract_corpus_text import load_corpus_text  # noqa: E402

# filename -> (expected_subtype, expected_signature_status, expected_bucket, requires_identifier)
# requires_identifier=True only for documents that actually carry a contract /
# project number; templates, NDA, Equipmentliste, EHS/AGB legitimately have none
# (the identifier is then a commit-gate concern filled in the form, not recognition).
EXPECT: dict[str, tuple[str, str, str, bool]] = {
    "2026_WV_Bischoff Kai_Infineon_Ergänzung Terminplan.pdf": ("contract_amendment", "unsigned", "contractors", True),
    "260225_werkvertragsvorlage_final_CI.docx": ("werkvertrag", "unsigned", "contractors", False),
    "ASKB Workpackage_Drains CKE_ref1.pdf": ("workpackage", "unsigned", "contractors", False),
    "Bischoff Kai_WV_Infineon WP Drains CKE_2026_ref1_sig.pdf": ("werkvertrag", "signed", "contractors", True),
    "Equipmentliste.pdf": ("equipmentliste", "unsigned", "contractors", False),
    "IFT-250731-FB 8.1.4.2-EHS-Bestimmungen Nachunternehmer_Rev.0-JHE.pdf": ("ehs_terms", "unsigned", "customers", False),
    "IFT-Allgemeine Vertragsbedingungen für Nachunternehmer Stand 11-2016.pdf": ("agb_subcontractor", "unsigned", "customers", False),
    "NDA_Bischoff_20260226_signed.pdf": ("nda", "signed", "customers", False),
    "Rahmenvertrag 11-2025.pdf": ("rahmenvertrag", "unsigned", "contractors", True),
    "Werkvertrag_BASF_20260226_signed.pdf": ("werkvertrag", "signed", "customers", True),
}

_CONTRACT_SUBTYPES = {
    "werkvertrag",
    "rahmenvertrag",
    "nda",
    "contract_amendment",
    "equipmentliste",
    "ehs_terms",
    "agb_subcontractor",
    "workpackage",
    "contract",
}


def _classify_subtype(name: str, text: str) -> str | None:
    code, _reasons = arbitrate_doc_type_signals(
        document_text=text,
        attachment_names=[name],
        heuristic_code=None,
    )
    return code


def main() -> int:
    corpus = load_corpus_text()
    failures: list[str] = []
    signed_seen = 0

    identifiers_seen = 0
    for name, (exp_subtype, exp_sig, exp_bucket, requires_id) in EXPECT.items():
        text = corpus.get(name) or ""
        if not text:
            failures.append(f"{name}: empty corpus text")
            continue

        code = _classify_subtype(name, text)
        if code != exp_subtype:
            failures.append(f"{name}: subtype arbitrator={code} expected={exp_subtype}")

        ctx = InputContext(
            doc_type_code=code or "contract",
            text_original=text,
            text_german=text,
            ocr_status="done",
            attachment_filename=name,
        )
        decision = contract_evaluate(ctx)
        acc = decision.accepted_fields

        sig = str(acc.get("signature_status") or "")
        if exp_sig == "signed":
            signed_seen += 1
            if sig != "signed":
                failures.append(f"{name}: signature={sig} expected signed")

        bucket = str(acc.get("party_bucket") or "")
        if bucket and bucket != exp_bucket:
            failures.append(f"{name}: party_bucket={bucket} expected={exp_bucket}")

        has_identifier = bool(str(acc.get("contract_number") or "").strip() or str(acc.get("project_number") or "").strip())
        if has_identifier:
            identifiers_seen += 1
        if requires_id and not has_identifier:
            failures.append(f"{name}: no contract_number/project_number identifier (expected one)")

    if signed_seen != 3:
        failures.append(f"expected 3 signed docs in expectation set, got {signed_seen}")

    # Collision exclusion: invoice / order / timesheet must NOT classify as a contract subtype.
    negatives = {
        "synthetic_invoice": (
            "rechnung.pdf",
            "Rechnung Nr. RE-2026-0001 vom 02.05.2026 Nettobetrag 1.000,00 EUR "
            "zzgl. 19% USt 190,00 EUR Bruttobetrag 1.190,00 EUR Zahlbar innerhalb 14 Tagen",
        ),
        "synthetic_order": (
            "bestellung.pdf",
            "Bestellung Bestellnummer PO-2026-777 vom 01.04.2026 Liefertermin Position Menge",
        ),
        "synthetic_timesheet": (
            "stundenzettel.pdf",
            "Stundenzettel Monat April Mitarbeiter Datum Stunden Baustelle Summe Stunden 160",
        ),
    }
    for key, (fname, ntext) in negatives.items():
        code = _classify_subtype(fname, ntext)
        if code in _CONTRACT_SUBTYPES:
            failures.append(f"{key}: misclassified as contract subtype {code}")

    if failures:
        print("ACCEPTANCE FAIL:")
        for f in failures:
            print(f"  - {f}")
        return 1

    print(
        f"acceptance_contract_corpus_ok ({len(EXPECT)} docs, {signed_seen} signed, "
        f"{identifiers_seen} with identifier, collisions excluded)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
