"""Parity smoke for email_bool + invoice_bool extractions."""
from __future__ import annotations

from app.services.matchers.email_bool import (
    classify_mail_heuristic,
    effective_doc_type_code,
    resolve_message_classification,
)
from app.services.matchers.invoice_bool import (
    extract_invoice_date_with_evidence,
    extract_invoice_number_hint,
    extract_tax_id_with_evidence,
)


def main() -> None:
    cls = classify_mail_heuristic(
        subject="Rechnung 71-2026",
        sender="billing@example.pl",
        body_preview="Faktura VAT",
        attachment_names=["Faktura_71-2026.pdf"],
    )
    assert effective_doc_type_code(cls) in {"subcontractor_invoice", "supplier_invoice"}, cls

    sample = (
        "Rechnungsdatum: 15.03.2026\n"
        "Rechnungsnummer: INV-2026-71\n"
        "USt-IdNr DE123456789\n"
    )
    date_ev = extract_invoice_date_with_evidence(sample)
    assert date_ev.get("value") == "2026-03-15", date_ev
    nr = extract_invoice_number_hint(sample)
    assert nr == "INV-2026-71", nr
    tax = extract_tax_id_with_evidence(sample)
    assert str(tax.get("value") or "").startswith("DE"), tax

    print("parity_smoke_ok")


if __name__ == "__main__":
    main()
