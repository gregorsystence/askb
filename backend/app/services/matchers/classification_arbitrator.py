"""Attachment-scoped classification arbitration: invoice / order / account."""
from __future__ import annotations

import re

_IBAN_PATTERN = re.compile(
    r"\b([A-Z]{2}\s?[0-9]{2}(?:\s?[A-Z0-9]){11,30})\b",
    re.IGNORECASE,
)
_STATEMENT_LABELS = (
    "kontoauszug",
    "kontoauszüge",
    "kontoauszuege",
    "bank statement",
    "account statement",
    "kontoumsätze",
    "kontoumsaetze",
)
_ORDER_LABELS = (
    "bestellung",
    "bestellnummer",
    "purchase order",
    "order number",
    "po number",
    "auftrag",
)
_INVOICE_LABELS = (
    "rechnung",
    "invoice",
    "faktura",
    "rechnungsnummer",
    "invoice number",
)
_ORDER_NR_PATTERN = re.compile(
    r"(?:bestell(?:nummer|nr\.?|[-\s]?nr)|purchase\s+order|order(?:\s+number|\s+no\.?)?|po(?:\s+number|\s+nr\.?)?)\s*[:#\-]?\s*([A-Z0-9][A-Z0-9/.\-]{2,})",
    re.IGNORECASE,
)
_INVOICE_NR_PATTERN = re.compile(
    r"(?:rechnungs(?:nummer|nr\.?|[-\s]?nr)|invoice(?:\s+number|\s+no\.?)?|faktura(?:\s+nr\.?)?)\s*[:#\-]?\s*([A-Z0-9][A-Z0-9/.\-]{2,})",
    re.IGNORECASE,
)
_DATE_LINE_PATTERN = re.compile(r"\b(\d{2})[./-](\d{2})[./-](\d{4})\b")
_AMOUNT_PATTERN = re.compile(r"\b(?:netto|brutto|mwst|ust|vat|summe)\b", re.IGNORECASE)
_TRANSACTION_KEYWORDS = ("soll", "haben", "saldo", "umsatz", "buchung")
_BANK_KEYWORDS = ("sparkasse", "volksbank", "deutsche bank", "commerzbank", "santander", "ing-diba", "postbank")
_POSITION_KEYWORDS = ("positionsliste", "artikel", "menge", "stück", "pos.", "line item", "quantity")


def _blob(*parts: str | None) -> str:
    return " ".join(str(p or "").strip() for p in parts if str(p or "").strip()).lower()


def _has_any(text: str, labels: tuple[str, ...]) -> bool:
    return any(label in text for label in labels)


def _transaction_table_detected(text: str) -> bool:
    if not _has_any(text, _TRANSACTION_KEYWORDS):
        return False
    dates = _DATE_LINE_PATTERN.findall(text)
    return len(dates) >= 3


def _invoice_amount_cluster(text: str) -> bool:
    hits = _AMOUNT_PATTERN.findall(text)
    return len(hits) >= 2


def arbitrate_doc_type_signals(
    *,
    subject: str | None = None,
    sender: str | None = None,
    attachment_names: list[str] | None = None,
    document_text: str | None = None,
    heuristic_code: str | None = None,
) -> tuple[str | None, list[str]]:
    """Return winning doc_type from signals, or None to keep heuristic."""
    text = _blob(subject, sender, document_text, " ".join(attachment_names or []))
    reasons: list[str] = []

    iban = bool(_IBAN_PATTERN.search(text))
    statement_label = _has_any(text, _STATEMENT_LABELS)
    transaction_table = _transaction_table_detected(text)
    bank_name = _has_any(text, _BANK_KEYWORDS)
    account_winner = iban and (statement_label or transaction_table or bank_name)

    order_label = _has_any(text, _ORDER_LABELS)
    order_number = bool(_ORDER_NR_PATTERN.search(text))
    position_list = _has_any(text, _POSITION_KEYWORDS)
    invoice_label = _has_any(text, _INVOICE_LABELS)
    invoice_number = bool(_INVOICE_NR_PATTERN.search(text))
    invoice_cluster = _invoice_amount_cluster(text)

    if "zahlungsbestätigung" in text or "zahlungsbestaetigung" in text:
        if not invoice_number and not invoice_cluster:
            reasons.append("payment_confirmation_not_invoice")
            return "other_proof", reasons

    if account_winner:
        reasons.append("account_signal_iban_and_statement_or_transactions")
        return "bank_statement", reasons

    if order_label and order_number and not account_winner and not invoice_cluster:
        if position_list or order_label:
            reasons.append("order_signal_label_and_number")
            return "purchase_order", reasons

    if invoice_label and (invoice_number or invoice_cluster) and not account_winner:
        if "subunternehmer" in text or "faktura" in text or ".pl" in (sender or "").lower():
            reasons.append("invoice_signal_subcontractor")
            return "subcontractor_invoice", reasons
        reasons.append("invoice_signal_supplier")
        return "supplier_invoice", reasons

    return None, reasons


__all__ = ["arbitrate_doc_type_signals"]
