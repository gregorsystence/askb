#!/usr/bin/env python3
"""Polish Faktura PDFs must not classify as A1/schein when invoice signals are present."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.db import SessionLocal
from app.services.matchers.classification_validate import _looks_like_invoice_document, validate_classification_candidate
from app.services.matchers.classify_attachment import classify_attachment_after_text
from app.services.matchers.email_bool import arbitrate_attachment_classification

FAKTURA_TEXT = """
Wartość
3 420,00 EUR
14 440,61 PLN
Faktura numer
2/02/2026
Data wystawienia:
2026-02-27
Termin płatności:
2026-04-13
Sprzedawca
Nabywca
TOPWELD GRACJAN GRZEŚKÓW
NIP 6152078577
PL97114020040000331225666220
""".strip()


def main() -> int:
    if not _looks_like_invoice_document(FAKTURA_TEXT.lower()):
        print("FAIL: Polish Faktura OCR text not detected as invoice-like")
        return 1

    for schein_code in ("a1", "tax_certificate"):
        validated, reasons = validate_classification_candidate(schein_code, text=FAKTURA_TEXT.lower())
        if validated in {"a1", "tax_certificate"}:
            print(f"FAIL: {schein_code} not blocked, got {validated!r} reasons={reasons}")
            return 1
        if schein_code == "tax_certificate" and validated is not None:
            print(f"FAIL: tax_certificate should be rejected on invoice text, got {validated!r}")
            return 1

    db = SessionLocal()
    try:
        meta = classify_attachment_after_text(
            db=db,
            subject="Rechnung 2/02/2026 Grzeskow",
            sender="gracjangrzeskow2@gmail.com",
            body_hint=None,
            attachment_name="faktura-2-02-2026.pdf",
            text_original=FAKTURA_TEXT,
            text_german=FAKTURA_TEXT,
        )
        hint = str(meta.get("classification_hint") or "")
        if "invoice" not in hint:
            print(f"FAIL: classify_attachment_after_text -> {hint!r}")
            return 1

        winner, reason, flags = arbitrate_attachment_classification(
            subject="Rechnung 2/02/2026 Grzeskow",
            sender="gracjangrzeskow2@gmail.com",
            attachment_names=["faktura-2-02-2026.pdf"],
            document_text=FAKTURA_TEXT,
            heuristic_code="tax_certificate",
            llm_code=None,
            llm_confidence=0.0,
            mail_classification="email_rechnungen",
        )
        if winner in {"a1", "tax_certificate", "other_proof"}:
            print(f"FAIL: mail invoice lock allowed schein winner {winner!r} reason={reason}")
            return 1
        if "mail_invoice_lock" not in reason and "invoice" not in reason:
            print(f"FAIL: unexpected arbitration reason {reason!r} flags={flags}")
            return 1
    finally:
        db.close()

    print("OK smoke_faktura_polish_invoice_guard")
    return 0


if __name__ == "__main__":
    sys.exit(main())
