"""Bank CSV profile detection and row parsing (DKB, N26)."""
from __future__ import annotations

import csv
import hashlib
import io
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any


@dataclass
class ParsedCsvRow:
    source_bank_profile: str
    csv_row_no: int
    booking_date: date | None
    value_date: date | None
    amount: Decimal | None
    signed_amount: Decimal | None
    currency: str
    direction: str | None
    counterparty_name: str | None
    counterparty_iban: str | None
    counterparty_bic: str | None
    account_holder_name: str | None
    own_iban: str | None
    own_account_label: str | None
    purpose: str | None
    transaction_type: str | None
    customer_reference: str | None
    creditor_id: str | None
    mandate_reference: str | None
    raw_csv_row: dict[str, Any]
    column_mapping: dict[str, Any]
    row_fingerprint: str
    import_meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class FilePreflight:
    filename: str
    profile: str
    row_count: int
    iban_present: int
    column_mapping: dict[str, str]
    import_meta: dict[str, Any]
    warnings: list[str]


def normalize_iban(value: str | None) -> str | None:
    if not value:
        return None
    cleaned = re.sub(r"\s+", "", str(value).upper().strip())
    return cleaned or None


def normalize_name(value: str | None) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip().lower())


def parse_de_amount(raw: str | None) -> Decimal | None:
    if raw is None:
        return None
    text = str(raw).strip().replace("\xa0", " ").replace("€", "").strip()
    if not text:
        return None
    negative = text.startswith("-")
    text = text.lstrip("-+").strip()
    try:
        if "," in text:
            text = text.replace(".", "").replace(",", ".")
        elif "." in text:
            left, right = text.rsplit(".", 1)
            if right.isdigit() and len(right) == 3 and left.replace(".", "").isdigit():
                text = left.replace(".", "") + right
        val = Decimal(text)
        return -val if negative else val
    except (InvalidOperation, ValueError):
        return None


def parse_en_amount(raw: str | None) -> Decimal | None:
    if raw is None:
        return None
    text = str(raw).strip().replace(",", "")
    if not text:
        return None
    try:
        return Decimal(text)
    except (InvalidOperation, ValueError):
        return None


def parse_de_date(raw: str | None) -> date | None:
    if not raw:
        return None
    text = str(raw).strip()
    m = re.match(r"^(\d{1,2})\.(\d{1,2})\.(\d{2,4})$", text)
    if not m:
        return None
    day, month, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if year < 100:
        year += 2000
    try:
        return date(year, month, day)
    except ValueError:
        return None


def parse_iso_date(raw: str | None) -> date | None:
    if not raw:
        return None
    text = str(raw).strip()[:10]
    try:
        parts = text.split("-")
        if len(parts) != 3:
            return None
        return date(int(parts[0]), int(parts[1]), int(parts[2]))
    except (ValueError, IndexError):
        return None


def row_fingerprint(
    profile: str,
    booking_date: date | None,
    amount: Decimal | None,
    counterparty_name: str | None,
    counterparty_iban: str | None,
    purpose: str | None,
) -> str:
    payload = "|".join(
        [
            profile,
            booking_date.isoformat() if booking_date else "",
            str(amount) if amount is not None else "",
            normalize_name(counterparty_name),
            normalize_iban(counterparty_iban) or "",
            normalize_name(purpose)[:120],
        ]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def detect_profile(first_lines: list[str]) -> str | None:
    if not first_lines:
        return None
    first = first_lines[0].strip().lower()
    if first.startswith('"girokonto"') or first.startswith("girokonto"):
        return "dkb"
    if "booking date" in first.lower():
        return "n26"
    joined = " ".join(first_lines[:6]).lower()
    if "buchungsdatum" in joined and "umsatztyp" in joined:
        return "dkb"
    return None


def _read_text(path: Path) -> str:
    for encoding in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            return path.read_text(encoding=encoding)
        except UnicodeDecodeError:
            continue
    return path.read_text(encoding="utf-8", errors="replace")


def preflight_file(path: Path) -> FilePreflight:
    text = _read_text(path)
    lines = text.splitlines()
    profile = detect_profile(lines[:8])
    if not profile:
        return FilePreflight(
            filename=path.name,
            profile="unknown",
            row_count=0,
            iban_present=0,
            column_mapping={},
            import_meta={},
            warnings=["Unbekanntes CSV-Format"],
        )
    rows = parse_csv_file(path)
    iban_count = sum(1 for r in rows if r.counterparty_iban)
    warnings: list[str] = []
    if rows and iban_count / len(rows) < 0.5:
        warnings.append(f"IBAN nur in {iban_count}/{len(rows)} Zeilen")
    mapping = rows[0].column_mapping if rows else {}
    meta = rows[0].import_meta if rows else {}
    return FilePreflight(
        filename=path.name,
        profile=profile,
        row_count=len(rows),
        iban_present=iban_count,
        column_mapping={k: v.get("source", v) if isinstance(v, dict) else v for k, v in mapping.items()},
        import_meta=meta,
        warnings=warnings,
    )


def parse_csv_file(path: Path) -> list[ParsedCsvRow]:
    text = _read_text(path)
    lines = text.splitlines()
    profile = detect_profile(lines[:8])
    if profile == "dkb":
        return _parse_dkb(path.name, text)
    if profile == "n26":
        return _parse_n26(path.name, text)
    return []


def _parse_dkb(filename: str, text: str) -> list[ParsedCsvRow]:
    lines = text.splitlines()
    own_iban: str | None = None
    import_meta: dict[str, Any] = {}
    header_idx: int | None = None
    for idx, line in enumerate(lines):
        if line.lower().startswith('"girokonto"') or line.lower().startswith("girokonto"):
            parts = next(csv.reader([line], delimiter=";"))
            if len(parts) >= 2:
                own_iban = normalize_iban(parts[1].strip('"'))
        elif line.lower().startswith('"zeitraum:"') or line.lower().startswith("zeitraum:"):
            parts = next(csv.reader([line], delimiter=";"))
            if len(parts) >= 2:
                import_meta["period"] = parts[1].strip('"')
        elif "buchungsdatum" in line.lower() and "umsatztyp" in line.lower():
            header_idx = idx
            break

    if header_idx is None:
        return []

    reader = csv.DictReader(
        io.StringIO("\n".join(lines[header_idx:])),
        delimiter=";",
        quotechar='"',
    )
    out: list[ParsedCsvRow] = []
    column_mapping = {
        "booking_date": {"source": "Buchungsdatum", "confidence": 1.0},
        "value_date": {"source": "Wertstellung", "confidence": 1.0},
        "counterparty_name": {"source": "Zahlungsempfänger*in|Zahlungspflichtige*r", "confidence": 1.0},
        "purpose": {"source": "Verwendungszweck", "confidence": 1.0},
        "direction": {"source": "Umsatztyp", "confidence": 1.0},
        "counterparty_iban": {"source": "IBAN", "confidence": 1.0},
        "amount": {"source": "Betrag (€)", "confidence": 1.0},
        "customer_reference": {"source": "Kundenreferenz", "confidence": 1.0},
    }

    for row_no, raw in enumerate(reader, start=header_idx + 2):
        if not any(str(v or "").strip() for v in raw.values()):
            continue
        umsatztyp = str(raw.get("Umsatztyp") or raw.get("Umsatztyp ") or "").strip()
        payer = str(raw.get("Zahlungspflichtige*r") or "").strip()
        payee = str(raw.get("Zahlungsempfänger*in") or raw.get("Zahlungsempfänger*in ") or "").strip()
        if umsatztyp.lower() == "ausgang":
            direction = "outbound"
            counterparty = payee or payer
        elif umsatztyp.lower() == "eingang":
            direction = "inbound"
            counterparty = payer or payee
        else:
            direction = None
            counterparty = payee or payer

        signed = parse_de_amount(raw.get("Betrag (€)"))
        amount = abs(signed) if signed is not None else None
        booking = parse_de_date(raw.get("Buchungsdatum"))
        value = parse_de_date(raw.get("Wertstellung"))
        iban = normalize_iban(raw.get("IBAN"))
        purpose = str(raw.get("Verwendungszweck") or "").strip() or None
        cust_ref = str(raw.get("Kundenreferenz") or "").strip() or None

        fp = row_fingerprint("dkb", booking, amount, counterparty, iban, purpose)
        out.append(
            ParsedCsvRow(
                source_bank_profile="dkb",
                csv_row_no=row_no,
                booking_date=booking,
                value_date=value,
                amount=amount,
                signed_amount=signed,
                currency="EUR",
                direction=direction,
                counterparty_name=counterparty or None,
                counterparty_iban=iban,
                counterparty_bic=None,
                account_holder_name=counterparty or None,
                own_iban=own_iban,
                own_account_label=None,
                purpose=purpose,
                transaction_type=umsatztyp or None,
                customer_reference=cust_ref,
                creditor_id=str(raw.get("Gläubiger-ID") or "").strip() or None,
                mandate_reference=str(raw.get("Mandatsreferenz") or "").strip() or None,
                raw_csv_row=dict(raw),
                column_mapping=column_mapping,
                row_fingerprint=fp,
                import_meta={**import_meta, "own_iban": own_iban},
            )
        )
    return out


def _parse_n26(filename: str, text: str) -> list[ParsedCsvRow]:
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        return []

    column_mapping = {
        "booking_date": {"source": "Booking Date", "confidence": 1.0},
        "value_date": {"source": "Value Date", "confidence": 1.0},
        "counterparty_name": {"source": "Partner Name", "confidence": 1.0},
        "counterparty_iban": {"source": "Partner Iban", "confidence": 1.0},
        "transaction_type": {"source": "Type", "confidence": 1.0},
        "purpose": {"source": "Payment Reference", "confidence": 1.0},
        "own_account_label": {"source": "Account Name", "confidence": 1.0},
        "amount": {"source": "Amount (EUR)", "confidence": 1.0},
    }

    out: list[ParsedCsvRow] = []
    for row_no, raw in enumerate(reader, start=2):
        if not any(str(v or "").strip() for v in raw.values()):
            continue
        signed = parse_en_amount(raw.get("Amount (EUR)"))
        amount = abs(signed) if signed is not None else None
        booking = parse_iso_date(raw.get("Booking Date"))
        value = parse_iso_date(raw.get("Value Date"))
        iban = normalize_iban(raw.get("Partner Iban"))
        name = str(raw.get("Partner Name") or "").strip() or None
        purpose = str(raw.get("Payment Reference") or "").strip() or None
        tx_type = str(raw.get("Type") or "").strip() or None
        account_label = str(raw.get("Account Name") or "").strip() or None

        if signed is not None:
            direction = "inbound" if signed > 0 else "outbound"
        else:
            direction = None

        fp = row_fingerprint("n26", booking, amount, name, iban, purpose)
        out.append(
            ParsedCsvRow(
                source_bank_profile="n26",
                csv_row_no=row_no,
                booking_date=booking,
                value_date=value,
                amount=amount,
                signed_amount=signed,
                currency=str(raw.get("Original Currency") or "EUR").strip() or "EUR",
                direction=direction,
                counterparty_name=name,
                counterparty_iban=iban,
                counterparty_bic=None,
                account_holder_name=name,
                own_iban=None,
                own_account_label=account_label,
                purpose=purpose,
                transaction_type=tx_type,
                customer_reference=None,
                creditor_id=None,
                mandate_reference=None,
                raw_csv_row=dict(raw),
                column_mapping=column_mapping,
                row_fingerprint=fp,
                import_meta={},
            )
        )
    return out
