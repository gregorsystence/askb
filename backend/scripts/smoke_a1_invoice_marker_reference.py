#!/usr/bin/env python3
"""Reference smoke: real A1 template vs real Polish invoice.

Asserts:
  A1 template (paralusz)  -> _has_strong_a1_marker=True,  validate=a1, not invoice-like
  Polish faktura 08/2026  -> _has_strong_a1_marker=False, a1 rejected, classified as invoice

Run from backend/:
    .venv/bin/python -m scripts.smoke_a1_invoice_marker_reference
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.matchers.classification_validate import (
    _has_strong_a1_marker,
    _looks_like_invoice_document,
    validate_classification_candidate,
)
from app.services.matchers.classify_attachment import classify_attachment_after_text
from app.core.db import SessionLocal

# ── Real A1 text (from datastore/vorlagen/A1/2025-09-01_a1_bescheinigung_paralusz.pdf) ───
A1_TEXT = """
INFORMACJE DLA POSIADACZA
Niniejsze zaświadczenie wydaje się w celu potwierdzenia, któremu ustawodawstwu dotyczącemu zabezpieczenia
społecznego Pan/Pani podlega, oraz poświadczenia, że nie jest Pan/Pani zobowiązany(-a) do opłacania składek w innym
państwie.
1. DANE OSOBOWE POSIADACZA
1.1 Osobisty numer identyfikacyjny 97012607411
1.2 Nazwisko PARALUSZ
1.3 Imiona BARTOSZ
1.5 Data urodzenia 1997-01-26
2. USTAWODAWSTWO PAŃSTWA CZŁONKOWSKIEGO MAJĄCE ZASTOSOWANIE
2.1 Państwo członkowskie PL
2.2 Data rozpoczęcia 2025-08-28  2.3 Data zakończenia 2026-08-27
4.3 Nazwisko lub nazwa przedsiębiorstwa P.U. BARTOSZ PARALUSZ
6.1 Nazwa Zakład Ubezpieczeń Społecznych, Oddział w Legnicy
Ważność zaświadczenia A1 można potwierdzić na stronie: www.zus.pl/a1
The validity of the A1 certificate can be confirmed at: www.lang.zus.pl/en/a1
Rozporządzenia UE nr 883/2004 oraz 987/2009
A1 Zaświadczenie o ustawodawstwie dotyczącym zabezpieczenia społecznego mającym zastosowanie do osoby uprawnionej
Koordynacja systemów zabezpieczenia społecznego
©Komisja Europejska
""".strip()

# ── Real Polish invoice text (faktura-08-2026_1.pdf) ────────────────────────
FAKTURA_TEXT = """
Miejsce wystawienia Bolesławiec
Data wystawienia 31-05-2026
Data sprzedaży 31-05-2026
Sprzedawca
KRZYSZTOF SŁOBODZIAN
NIP: 6121875232
ul. Ceramiczna 67
59-700 Bolesławiec
Nabywca
IASP SPÓŁKA Z OGRANICZONĄ ODPOWIEDZIALNOŚCIĄ
NIP: 6161578948
ul. Lwowska 12 / 10
59-620 Gryfów Śląski
Faktura 08/2026
Numer KSeF: 6121875232-20260531-790F46000001-22
Lp. Nazwa towaru lub usługi Jm. Ilość Cena Wartość
1 Budowa trasy i orurowania według umowy Nr PL09-2025 szt. 1 3 430,00 3 430,00
Razem (EUR) 3 430,00
Sposób płatności przelew
Numer konta, SWIFT: WBKPPLPP
PL44 1090 1939 0000 0001 5577 9760
Wartość 3 430,00 EUR 14 516,45 PLN
Do zapłaty 3 430,00 EUR
Przeliczona wartość: 14 516,45 PLN
Przeliczono po kursie 1 EUR = 4,2322 PLN, tabela kursów średnich NBP 103/A/NBP/2026 z dnia 29-05-2026
Fakturowo.pl 1 / 1
""".strip()


def _check(label: str, condition: bool, msg: str) -> bool:
    if not condition:
        print(f"FAIL [{label}]: {msg}")
        return False
    print(f"ok   [{label}]: {msg}")
    return True


def main() -> int:
    ok = True

    # ── A1 template assertions ──────────────────────────────────────────────
    a1_blob = A1_TEXT.lower()

    ok &= _check(
        "A1-strong-marker",
        _has_strong_a1_marker(a1_blob),
        "_has_strong_a1_marker is True for paralusz A1 template",
    )
    ok &= _check(
        "A1-not-invoice-like",
        not _looks_like_invoice_document(a1_blob),
        "_looks_like_invoice_document is False for A1 template",
    )
    validated_a1, reasons_a1 = validate_classification_candidate("a1", text=a1_blob)
    ok &= _check(
        "A1-validate-passes",
        validated_a1 == "a1",
        f"validate_classification_candidate('a1') -> 'a1' (got {validated_a1!r}, reasons={reasons_a1})",
    )

    # ── Polish faktura assertions ───────────────────────────────────────────
    fk_blob = FAKTURA_TEXT.lower()

    ok &= _check(
        "FAKTURA-invoice-like",
        _looks_like_invoice_document(fk_blob),
        "_looks_like_invoice_document is True for faktura-08-2026",
    )
    ok &= _check(
        "FAKTURA-no-strong-a1",
        not _has_strong_a1_marker(fk_blob),
        "_has_strong_a1_marker is False for faktura-08-2026",
    )
    validated_fk, reasons_fk = validate_classification_candidate("a1", text=fk_blob)
    ok &= _check(
        "FAKTURA-a1-rejected",
        validated_fk is None,
        f"validate_classification_candidate('a1') -> None for faktura (got {validated_fk!r}, reasons={reasons_fk})",
    )

    # ── Full attachment classification path (DB required) ──────────────────
    db = SessionLocal()
    try:
        meta = classify_attachment_after_text(
            db=db,
            subject="Faktura 08/2026 Slobodzian",
            sender="krzysztof.slobodzian@example.com",
            body_hint=None,
            attachment_name="faktura-08-2026_1.pdf",
            text_original=FAKTURA_TEXT,
            text_german=FAKTURA_TEXT,
        )
        hint = str(meta.get("classification_hint") or "")
        ok &= _check(
            "FAKTURA-classify-invoice",
            "invoice" in hint.lower(),
            f"classify_attachment_after_text -> hint contains 'invoice' (got {hint!r})",
        )
    finally:
        db.close()

    if ok:
        print("\nOK smoke_a1_invoice_marker_reference — all assertions passed")
        return 0
    print("\nFAIL smoke_a1_invoice_marker_reference — see above")
    return 1


if __name__ == "__main__":
    sys.exit(main())
