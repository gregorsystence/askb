"""Attachment-scoped classification arbitration: invoice / order / account."""
from __future__ import annotations

import re

_IBAN_PATTERN = re.compile(
    r"\b([A-Z]{2}\s?[0-9]{2}(?:\s?[A-Z0-9]){11,30})\b",
    re.IGNORECASE,
)
_VATIN_DE_PATTERN = re.compile(r"\b(?:vatin|vat\s*id|ust)\s*:?\s*(de\s?\d{9})\b", re.IGNORECASE)
_FS_INVOICE_PATTERN = re.compile(r"\bfaktura\s+fs\s+\d+\s*/\s*\d{4}\b", re.IGNORECASE)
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
    "beleg",
    "invoice",
    "faktura",
    "fakture",
    "faktury",
    "rechnungsnummer",
    "invoice number",
    "numer faktury",
)
_ORDER_NR_PATTERN = re.compile(
    r"(?:bestell(?:nummer|nr\.?|[-\s]?nr)|purchase\s+order|order(?:\s+number|\s+no\.?)?|po(?:\s+number|\s+nr\.?)?)\s*[:#\-]?\s*([A-Z0-9][A-Z0-9/.\-]{2,})",
    re.IGNORECASE,
)
_FV_INVOICE_PATTERN = re.compile(
    r"\bfaktura\s+fv\s+\d+\s*/\s*\d{2,4}\b",
    re.IGNORECASE,
)
_INVOICE_NR_PATTERN = re.compile(
    r"(?:rechnungs(?:nummer|nr\.?|[-\s]?nr)|invoice(?:\s+number|\s+no\.?)?|faktura(?:\s+nr\.?)?|rechnung(?:\s+nummer)?|numer\s+faktury|rachunek(?:\s+(?:nr\.?|numer))?)\s*[:#\-]?\s*((?:FV\s*)?[0-9]{1,4}[./-][0-9]{1,2}(?:[./-][0-9]{1,4})?)",
    re.IGNORECASE,
)
_DATE_LINE_PATTERN = re.compile(r"\b(\d{2})[./-](\d{2})[./-](\d{4})\b")
_AMOUNT_PATTERN = re.compile(
    r"\b(?:netto|brutto|mwst|ust|vat|summe|razem|wartość|wartosc|do zapłaty|do zaplaty)\b",
    re.IGNORECASE,
)
_TIMESHEET_LABELS = (
    "stundennachweis",
    "stundenzettel",
    "stundenabrechnung",
    "geleistete stunden",
    "geleisteten stunden",
    "gesamte stunden",
    "arbeitsstunden",
    "timesheet",
    # Tisoware-specific structural marker (appears in every Tisoware summary footer;
    # will not appear in real invoices or bank statements).
    "bruttosollzeit",
    # Tisoware portrait page-header markers — present on every page, never in real bank statements.
    # These beat the bank_statement gate even when bruttosollzeit is truncated past the 8k cut.
    "monatsübersicht",
    "monatsubersicht",   # OCR de-accented variant
    "istzeit",
    "personengruppe",
    "personengrp",
    "998-subunternehmer",
)

# Tisoware structure markers used as a bank-statement negative guard.  When any of
# these appear in the text we are looking at a Tisoware payroll/timesheet document,
# not a bank statement, even if IBAN + Saldo/Soll co-occur (vocabulary collision).
_TISOWARE_STRUCTURE = (
    "monatsübersicht",
    "monatsubersicht",
    "personengrp",
    "998-subunternehmer",
)

# Contract amendment / Nachtrag keywords used as a bank-statement negative guard.
# A Werkvertrag supplement may contain IBAN (contractor letterhead) + Soll/Haben columns
# in the schedule, but it is never a real bank statement.
_CONTRACT_AMENDMENT_VETO = (
    "ergänzung",
    "ergaenzung",
    "nachtrag",
    "vertragsergänzung",
    "vertragsnaxtrag",
)
_TRANSACTION_KEYWORDS = ("soll", "haben", "saldo", "umsatz", "buchung")
_BANK_KEYWORDS = ("sparkasse", "volksbank", "deutsche bank", "commerzbank", "santander", "ing-diba", "postbank")
_POSITION_KEYWORDS = ("positionsliste", "artikel", "menge", "stück", "pos.", "line item", "quantity")

# Bestellung delineation markers. Mirrored in DB buzzwords (order_incoming_marker /
# order_outgoing_marker / order_exclusion) which order_bool consumes; the arbitrator is
# the frozen signal layer and cannot load the DB, so the constants live here too.
_ORDER_INCOMING_MARKERS = (
    "einkäufer",
    "einkaeufer",
    "ihre lieferantennummer",
    "unsere kundennummer",
    "incoterms",
    "einkaufsbedingungen",
    "lieferantenanschrift",
)
_ORDER_OUTGOING_MARKERS = (
    "vertragsnummer",
    "leistungsbeschreibung",
    "nachunternehmer",
    "bestellbetrag",
    "regiestunden",
)
_ORDER_ISSUER_MARKERS = ("askb anlagenservice", "info@askb.eu")
_ORDER_EXCLUSION_HEADERS = ("auftragsbestätigung", "auftragsbestaetigung", "lieferschein")
_ORDER_HARD_LABELS = ("bestellung", "bestellnummer", "bestell-nr", "bestell nr", "purchase order")
_ORDER_DE_NR_PATTERN = re.compile(r"\b(?:\d{9}-\d{9}-\d{3}|DE\d{2}-\d{3}-\d{3})\b", re.IGNORECASE)
_ORDER_NR_LOOSE_PATTERN = re.compile(r"bestell(?:ung|nummer|[-\s]?nr\.?)\s+([A-Z0-9][A-Z0-9/.\-]{3,})", re.IGNORECASE)
# Generic order structure markers (cover the IFT layout with techn./kaufm. Ansprechpartner
# and Beleg-Datum instead of Einkäufer/Lieferantennummer).
_ORDER_STRUCTURAL_MARKERS = (
    "lieferanschrift",
    "rechnungsanschrift",
    "liefertermin",
    "leistungszeitraum",
    "projekt-nr",
    "projektnr",
    "projekt :",
    "e-preis",
    "g-preis",
    "ansprechpartner",
    "beleg-datum",
    "zahlungsbedingungen",
)


# --- Contract family gate (mirrors seed_contract_markers_buzzwords; frozen layer cannot load DB) ---
# Headers that mean the document is NOT a contract (route stays unchanged).
_CONTRACT_EXCLUSION_HEADERS = (
    "rechnungsnummer",
    "rechnung nr",
    "lieferschein",
    "stundenzettel",
    "stundennachweis",
    "auftragsbestätigung",
    "auftragsbestaetigung",
    # Tisoware Monatsübersicht appears in the first ~80 chars → excludes contract classification
    "monatsübersicht",
    "monatsubersicht",
    "subcontractor hours",
)
# Title-region markers (checked in the first ~200 chars / document head). A genuine contract
# carries its type in the title; clauses deep in the body (e.g. "Ergänzungen dieses Vertrages",
# "Rechnung" payment clauses) must not flip the subtype. amendment is checked first because the
# amendment title also contains "werkvertrag".
_CONTRACT_AMENDMENT_TITLE = (
    "ergänzung zum werkvertrag",
    "ergaenzung zum werkvertrag",
    "ergänzung zum vertrag",
    "ergänzung zum rahmenvertrag",
    "ergänzung terminplan",
    "nachtrag zum werkvertrag",
    "nachtrag zum vertrag",
    "nachtrag nr",
    "1. nachtrag",
    "2. nachtrag",
)
_CONTRACT_NDA_TITLE = (
    "geheimhaltungsvereinbarung",
    "verschwiegenheitserklärung",
    "vertraulichkeitsvereinbarung",
    "non-disclosure",
)
_CONTRACT_EHS_TITLE = ("ehs-bestimmungen", "ehs- bestimmungen", "ehs bestimmungen")
_CONTRACT_AGB_TITLE = (
    "allgemeine vertragsbedingungen für nachunternehmer",
    "allgemeine vertragsbedingungen",
    "vertragsbedingungen für nachunternehmer",
)


def _strong_contract_header(text: str) -> str | None:
    """High-precision contract gate. Returns a contract subtype code or ``None``.

    Title-driven: a genuine contract names its type in the document head, so the
    subtype is read from the first ~500 chars. This beats the generic Bestellung gate
    (Werkvertrag/Ergänzung carry a Bestell-Nr. in the 9-9-3 Exyte format) and the
    invoice/amount-cluster signal WITHOUT swallowing real Rechnungen, Bestellungen,
    Lieferscheine or Timesheets (their identity sits in their own head too).
    """
    low = text.lower()
    # Widened from 200 to 500 — email subject + sender can exceed 200 chars, pushing
    # the amendment title ("Ergänzung zum WERKVERTRAG vom ...") out of the window.
    title = low[:500]
    # An invoice / Lieferschein / Stundenzettel / AB header means this is NOT a contract.
    if _has_any(title, _CONTRACT_EXCLUSION_HEADERS):
        return None
    if _has_any(title, _CONTRACT_AMENDMENT_TITLE):
        return "contract_amendment"
    if "werkvertrag" in title:
        return "werkvertrag"
    if "rahmenvertrag" in title:
        return "rahmenvertrag"
    if _has_any(title, _CONTRACT_NDA_TITLE):
        return "nda"
    if "equipmentliste" in title or "equipment liste" in title:
        return "equipmentliste"
    if _has_any(title, _CONTRACT_EHS_TITLE):
        return "ehs_terms"
    if _has_any(title, _CONTRACT_AGB_TITLE):
        return "agb_subcontractor"
    if _has_any(title, ("workpackage", "work package")):
        return "workpackage"
    # Filename-driven workpackage fallback ("ASKB Workpackage_*.pdf"); contract-exclusive,
    # and the title-based contract types above already won, so this cannot steal them.
    if _has_any(low, ("workpackage",)):
        return "workpackage"
    # Filename / full-text fallback for amendment documents whose title lands outside the
    # title window — e.g. "2026_WV_Bischoff_Kai_Infineon_Erg_nzung_Terminplan.pdf".
    # "ergänzung"/"nachtrag" anywhere in the text combined with "werkvertrag"/"_wv_" in
    # the filename is contract-exclusive (no invoice or bank statement would match both).
    if (_has_any(low, ("ergänzung", "ergaenzung", "nachtrag")) and
            (_has_any(low, ("werkvertrag",)) or "_wv_" in low or "/wv_" in low or " wv " in low)):
        return "contract_amendment"
    return None


_INVOICE_ATTACHMENT_NAME_PATTERN = re.compile(r"anhang.*rg[-_]?nr|anhang_rg", re.IGNORECASE)
_INVOICE_ATTACHMENT_TEXT_PATTERN = re.compile(r"anhang\s+zur\s+rechnung", re.IGNORECASE)
_INVOICE_FILENAME_PATTERN = re.compile(
    r"(?:abrechnung|rechnung|beleg|korrektur|invoice|faktur(?:a|e|y)|rachunek)",
    re.IGNORECASE,
)

# Polish "rachunek" means both "bill/invoice" and "(bank) account". Treat it as an invoice label
# ONLY when it is not part of the banking/A1 phrases ("na własny rachunek", "rachunek bankowy",
# "numer rachunku"). Corroboration (invoice number / amount cluster / PL party) is still required
# by the callers, so this stays a soft signal and never turns an A1/bank doc into an invoice.
_RACHUNEK_PATTERN = re.compile(r"\brachun(?:ek|ku)\b", re.IGNORECASE)
_RACHUNEK_EXCLUDE_PATTERN = re.compile(
    r"(?:na\s+w[l\u0142]asny\s+rachunek|dzia[lł]alno[śćsc]\s+na\s+w[l\u0142]asny\s+rachunek|osoba\s+prowadz[aą]ca\s+dzia[lł]alno[śćsc]\s+na\s+w[l\u0142]asny\s+rachunek|rachun(?:ek|ku)\s+bankow|numer\s+rachunku|nr\s+rachunku)",
    re.IGNORECASE,
)


def _has_rachunek_invoice_label(text: str) -> bool:
    matches = list(_RACHUNEK_PATTERN.finditer(text or ""))
    if not matches:
        return False
    for match in matches:
        start = max(0, match.start() - 80)
        end = min(len(text), match.end() + 80)
        window = text[start:end]
        if not _RACHUNEK_EXCLUDE_PATTERN.search(window):
            return True
    return False


def _blob(*parts: str | None) -> str:
    return " ".join(str(p or "").strip() for p in parts if str(p or "").strip()).lower()


def _looks_like_invoice_attachment(*, text: str, attachment_names: list[str] | None = None) -> bool:
    names = " ".join(str(name or "") for name in (attachment_names or []) if str(name or "").strip())
    if names and _INVOICE_ATTACHMENT_NAME_PATTERN.search(names):
        return True
    return bool(_INVOICE_ATTACHMENT_TEXT_PATTERN.search(text))


def _has_any(text: str, labels: tuple[str, ...]) -> bool:
    return any(label in text for label in labels)


def _normalize_iban_token(raw: str) -> str:
    return re.sub(r"\s+", "", str(raw or "")).upper()


def _looks_like_vatin_not_iban(raw: str) -> bool:
    token = _normalize_iban_token(raw)
    return bool(re.fullmatch(r"DE\d{9}", token))


def _iban_detected(text: str) -> bool:
    for match in _IBAN_PATTERN.finditer(text):
        token = _normalize_iban_token(match.group(1))
        if _looks_like_vatin_not_iban(token):
            continue
        # German IBAN is 22 chars; short DE+9 matches are VATIN on invoices.
        if token.startswith("DE") and len(token) < 20:
            continue
        return True
    return False


def _transaction_table_detected(text: str) -> bool:
    if not _has_any(text, _TRANSACTION_KEYWORDS):
        return False
    # VAT/accounting columns on invoices also use Soll/Haben — not a bank statement.
    if _has_any(text, _INVOICE_LABELS) and _INVOICE_NR_PATTERN.search(text):
        return False
    dates = _DATE_LINE_PATTERN.findall(text)
    return len(dates) >= 3


def _order_header_direction(text: str) -> str | None:
    """High-precision Bestellung gate covering BOTH layouts.

    Returns ``"received"`` (customer -> ASKB) or ``"sent"`` (ASKB -> subcontractor)
    when the document is unambiguously a purchase order, else ``None``. Designed to
    beat the generic invoice/amount-cluster signal WITHOUT swallowing real invoices,
    Auftragsbestätigungen, Lieferscheine or timesheets.
    """
    if not _has_any(text, _ORDER_HARD_LABELS):
        return None
    # A dominant Auftragsbestätigung / Lieferschein TITLE is NOT a Bestellung. Check only the
    # header region: orders frequently mention "Auftragsbestätigungen: ..." / "...lieferscheine@"
    # as instruction/email lines deep in the body, which must not exclude them.
    head = text[:280].lower()
    if _has_any(head, _ORDER_EXCLUSION_HEADERS):
        return None
    # A real invoice number (Rechnungsnummer/Faktura) means this is an invoice, not an order.
    # Orders only mention "Rechnungsanschrift" / "Rechnungen an ..." (no number).
    if _INVOICE_NR_PATTERN.search(text) or _FS_INVOICE_PATTERN.search(text) or _FV_INVOICE_PATTERN.search(text):
        return None
    order_number = bool(
        _ORDER_NR_PATTERN.search(text)
        or _ORDER_DE_NR_PATTERN.search(text)
        or _ORDER_NR_LOOSE_PATTERN.search(text)
    )
    if not order_number:
        return None
    incoming = sum(1 for m in _ORDER_INCOMING_MARKERS if m in text)
    outgoing = sum(1 for m in _ORDER_OUTGOING_MARKERS if m in text)
    issuer = _has_any(text, _ORDER_ISSUER_MARKERS)
    structural = sum(1 for m in _ORDER_STRUCTURAL_MARKERS if m in text)
    # Outgoing (ASKB -> subcontractor): own issuer header + outgoing markers.
    if outgoing >= 2 and issuer:
        return "sent"
    # Incoming (customer -> ASKB): explicit incoming markers ...
    if incoming >= 1:
        return "received"
    # ... or a generic order structure (covers IFT-style layout without Einkäufer label).
    if structural >= 2:
        return "received"
    # Highly specific customer-PO number formats (9-9-3 Exyte / DE-NN-NNN-NNN) combined with
    # the hard order label and no invoice number are unambiguous Bestellungen even when the
    # sparse header carries no explicit direction marker (e.g. Terminplan-Ergänzung).
    if _ORDER_DE_NR_PATTERN.search(text):
        return "received"
    return None


def _invoice_signal_winner(
    text: str,
    *,
    sender: str | None = None,
    attachment_names: list[str] | None = None,
    mail_direction: str | None = None,
) -> tuple[str | None, list[str]]:
    """Strong invoice signals win before bank/order heuristics (linear priority)."""
    reasons: list[str] = []
    if _looks_like_invoice_attachment(text=text, attachment_names=attachment_names):
        return None, reasons
    attachment_name_blob = " ".join(attachment_names or []).lower()
    if (
        str(mail_direction or "").strip().lower() == "sent"
        and attachment_names
        and len(attachment_names) >= 2
        and sum(1 for n in attachment_names if "rg-nr" in str(n).lower() or "rgnr" in str(n).lower()) >= 2
    ):
        reasons.append("invoice_signal_batch_su_forward")
        return "subcontractor_invoice", reasons
    invoice_label = (
        _has_any(text, _INVOICE_LABELS)
        or bool(_FS_INVOICE_PATTERN.search(text))
        or bool(_FV_INVOICE_PATTERN.search(text))
        or _has_rachunek_invoice_label(text)
    )
    invoice_number = bool(_INVOICE_NR_PATTERN.search(text) or _FS_INVOICE_PATTERN.search(text))
    invoice_cluster = _invoice_amount_cluster(text)
    polish_invoice_party = _has_any(text, ("sprzedawca", "nabywca", "nip"))
    if not invoice_label or not (invoice_number or invoice_cluster or polish_invoice_party):
        return None, reasons
    if str(mail_direction or "").strip().lower() == "sent":
        reasons.append("invoice_signal_outgoing")
        return "ausgangsrechnung", reasons
    if "subunternehmer" in text or "faktura" in text or ".pl" in (sender or "").lower():
        reasons.append("invoice_signal_subcontractor")
        return "subcontractor_invoice", reasons
    reasons.append("invoice_signal_supplier")
    return "supplier_invoice", reasons


def _invoice_amount_cluster(text: str) -> bool:
    hits = _AMOUNT_PATTERN.findall(text)
    return len(hits) >= 2


def _timesheet_doc_type(entity_kind: str | None) -> str:
    ek = str(entity_kind or "").strip().lower()
    if ek.startswith("kunde") or ek.startswith("mandant") or ek in {"customer"}:
        return "customer_timesheet"
    # Subunternehmer timesheets default to stundenzettel (on-site records).
    # Tisoware accounting documents are promoted to subcontractor_timesheet
    # later by timesheet_bool.py after subtype detection.
    if ek.startswith("subunternehmer") or ek in {"contractor"}:
        return "stundenzettel"
    return "stundenzettel"


def arbitrate_doc_type_signals(
    *,
    subject: str | None = None,
    sender: str | None = None,
    attachment_names: list[str] | None = None,
    document_text: str | None = None,
    heuristic_code: str | None = None,
    mail_direction: str | None = None,
    entity_kind: str | None = None,
) -> tuple[str | None, list[str]]:
    """Return winning doc_type from signals, or None to keep heuristic."""
    text = _blob(subject, sender, document_text, " ".join(attachment_names or []))
    reasons: list[str] = []

    if _looks_like_invoice_attachment(text=text, attachment_names=attachment_names):
        reasons.append("invoice_attachment_signal_locked")
        return "invoice_attachment", reasons

    if attachment_names:
        for name in attachment_names:
            low_name = str(name or "").lower()
            if _INVOICE_FILENAME_PATTERN.search(low_name):
                invoice_label = (
                    _has_any(text, _INVOICE_LABELS)
                    or "rechnung" in text
                    or "abrechnung" in text
                    or _has_rachunek_invoice_label(text)
                )
                if invoice_label or _invoice_amount_cluster(text):
                    reasons.append("invoice_filename_signal")
                    _ek = str(entity_kind or "").strip().lower()
                    if _ek == "subunternehmer":
                        return "subcontractor_invoice", reasons
                    if _ek in {"lieferant", "lieferantenkontakt"}:
                        return "supplier_invoice", reasons
                    # entity_kind unknown — fall back to text signals
                    if "subunternehmer" in text or ".pl" in (sender or "").lower():
                        return "subcontractor_invoice", reasons
                    return "supplier_invoice", reasons
            if "rg-nr" in low_name or "rgnr" in low_name or re.search(r"\brg[_-]", low_name):
                if _INVOICE_NR_PATTERN.search(text) or _invoice_amount_cluster(text):
                    reasons.append("rg_filename_invoice_signal")
                    return "subcontractor_invoice", reasons

    # Strong contract header wins over BOTH the order gate (Werkvertrag/Ergänzung carry a
    # Bestell-Nr. in the 9-9-3 format) and the invoice/amount-cluster signal. Every marker is
    # contract-exclusive, so this cannot swallow Rechnung/Bestellung/Lieferschein/Timesheet.
    contract_subtype = _strong_contract_header(text)
    if contract_subtype:
        reasons.append(f"contract_strong_header_{contract_subtype}")
        return contract_subtype, reasons

    # Strong Bestellung header wins over the generic invoice/amount-cluster signal.
    # Orders carry amounts (Nettobetrag/E-Preis/G-Preis) and the literal
    # "Rechnungsanschrift"/"Rechnungen an ...", which would otherwise be read as invoice.
    order_direction = _order_header_direction(text)
    if order_direction:
        reasons.append(f"order_strong_header_{order_direction}")
        return "purchase_order", reasons

    invoice_code, invoice_reasons = _invoice_signal_winner(
        text,
        sender=sender,
        attachment_names=attachment_names,
        mail_direction=mail_direction,
    )
    if invoice_code:
        reasons.extend(invoice_reasons)
        return invoice_code, reasons

    order_label = _has_any(text, _ORDER_LABELS)
    order_number = bool(_ORDER_NR_PATTERN.search(text))
    position_list = _has_any(text, _POSITION_KEYWORDS)
    invoice_number = bool(_INVOICE_NR_PATTERN.search(text))
    invoice_cluster = _invoice_amount_cluster(text)

    if "zahlungsbestätigung" in text or "zahlungsbestaetigung" in text:
        if not invoice_number and not invoice_cluster:
            reasons.append("payment_confirmation_not_invoice")
            return "other_proof", reasons

    # Timesheets must beat BOTH purchase orders and bank-statement signals.
    # A Stundennachweis/Tisoware Monatsübersicht carries project numbers, date tables,
    # and KW## tokens that can false-trigger IBAN + transaction detectors.  Timesheet
    # labels are strong domain markers — no real bank statement uses them.
    timesheet_label = _has_any(text, _TIMESHEET_LABELS)
    if timesheet_label and not invoice_cluster:
        reasons.append("timesheet_signal_before_order")
        return _timesheet_doc_type(entity_kind), reasons

    iban = _iban_detected(text)
    statement_label = _has_any(text, _STATEMENT_LABELS)
    transaction_table = _transaction_table_detected(text)
    bank_name = _has_any(text, _BANK_KEYWORDS)
    account_winner = iban and (statement_label or transaction_table or bank_name)

    # Tisoware portrait docs contain IBAN in the sender letterhead and column headers
    # Soll/Ist/Saldo — these trigger account_winner as a false positive.  Veto bank
    # when strong Tisoware page-header structure is present.
    if account_winner and any(m in text for m in _TISOWARE_STRUCTURE):
        account_winner = False
        reasons.append("tisoware_structure_vetoes_bank_statement")

    # Contract amendment / Nachtrag documents carry Projekt-Nr / Bestell-Nr identifiers
    # and contain IBAN only in the contractor's letterhead.  Veto bank when amendment
    # keywords co-occur with a project/order number marker.
    if account_winner and any(m in text for m in _CONTRACT_AMENDMENT_VETO) and (
        "projekt-nr" in text or "bestell-nr" in text or "projektnummer" in text or "bestell-nr." in text
    ):
        account_winner = False
        reasons.append("contract_amendment_signals_veto_bank_statement")

    if account_winner:
        reasons.append("account_signal_iban_and_statement_or_transactions")
        return "bank_statement", reasons

    if order_label and order_number and not invoice_cluster:
        # A dominant Auftragsbestätigung / Lieferschein TITLE in the header is NOT a
        # Bestellung (they reference order numbers too). Apply the same head-only
        # exclusion as the strong order gate so the weak fallback cannot swallow them.
        if _has_any(text[:280].lower(), _ORDER_EXCLUSION_HEADERS):
            reasons.append("order_signal_excluded_ab_or_lieferschein_header")
            return None, reasons
        if position_list or order_label:
            reasons.append("order_signal_label_and_number")
            return "purchase_order", reasons

    return None, reasons


__all__ = ["arbitrate_doc_type_signals"]
