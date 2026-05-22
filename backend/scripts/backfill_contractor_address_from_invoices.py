#!/usr/bin/env python3
"""Backfill missing contractor address fields from documents_invoices sender data.

Finds active contractors with incomplete address master data, looks up their
subcontractor invoices (sender_type=subunternehmer), and fills only empty
contractor fields from the best available invoice sender snapshot.

Default is dry-run; pass --apply to persist changes.

Usage:
  python scripts/backfill_contractor_address_from_invoices.py
  python scripts/backfill_contractor_address_from_invoices.py --apply
  python scripts/backfill_contractor_address_from_invoices.py --contractor-id <uuid> --verbose
"""
from __future__ import annotations

import argparse
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import desc, or_, select

from app.core.db import SessionLocal
from app.models.contractor import Contractor
from app.models.document_invoice import DocumentInvoice
from app.services.email_stage import _extract_invoice_party_fields

ACCOUNTING_MARKERS = (
    "biuro rachunkowe",
    "biuro.gargala",
    "rachunkowe.biuro",
    "fakturownia.pl",
    "noreply@",
)

ADDRESS_FIELDS = (
    "contractor_street",
    "contractor_house_number",
    "contractor_postal_code",
    "contractor_city",
    "contractor_country",
)

_GARBAGE_STREET_TOKENS = (
    "eur",
    "pln",
    "faktura",
    "rechnung",
    "invoice",
    "ausstellung",
    "regon",
    "steuernr",
    "nip",
    "kemberg",
    "auftraggeber",
    "sprzedawca",
    "tabela",
    "steuernummer",
)
_GARBAGE_CITY_TOKENS = (
    "ausstellungsdatum",
    "regon",
    "steuernr",
    "datum",
    "invoice date",
    "faktura",
    "z dnia",
    "tabela",
)
_YEAR_LIKE = re.compile(r"^20(2[0-9]|3[0-9])$")
_POSTAL_DE = re.compile(r"^\d{5}$")
_POSTAL_PL = re.compile(r"^\d{2}-\d{3}$|^\d{5}$")
_RECIPIENT_ADDRESS_SIGNATURES = (
    ("06901", "kemberg"),
    ("06901", "kemberg  de"),
    ("353882328",),
)
_MANDANT_CITY_TOKENS = ("kemberg", "askb", "anlagen")
_HOUSE_NUMBER = re.compile(r"^[0-9A-Za-z][0-9A-Za-z/\-]{0,9}$")


def _text(value: Any) -> str:
    return str(value or "").strip()


def _contractor_missing_address(contractor: Contractor) -> bool:
    return not (
        _text(contractor.contractor_street)
        and _text(contractor.contractor_postal_code)
        and _text(contractor.contractor_city)
    )


def _looks_like_accounting_sender(row: DocumentInvoice) -> bool:
    blob = " ".join(
        [
            _text(row.sender_name),
            _text(row.sender_firstname),
            _text(row.sender_email),
            _text(row.sender_company),
        ]
    ).lower()
    return any(marker in blob for marker in ACCOUNTING_MARKERS)


def _is_plausible_postal_code(value: str | None) -> bool:
    raw = _text(value).replace(" ", "")
    if not raw or _YEAR_LIKE.match(raw):
        return False
    return bool(_POSTAL_DE.match(raw) or _POSTAL_PL.match(raw))


def _is_plausible_street(value: str | None) -> bool:
    raw = _text(value)
    if len(raw) < 3 or len(raw) > 120 or "\n" in raw:
        return False
    low = raw.lower()
    if low in _GARBAGE_STREET_TOKENS:
        return False
    if any(token in low for token in _GARBAGE_STREET_TOKENS):
        return False
    if re.fullmatch(r"[\d\s./-]+", raw):
        return False
    if len(raw.split()) == 1 and len(raw) <= 4:
        return False
    if re.match(r"^[A-Za-zÄÖÜäöüß]\s+[A-Za-zÄÖÜäöüß]{1,2}$", raw):
        return False
    return True


def _is_plausible_city(value: str | None) -> bool:
    raw = _text(value).split("\n", 1)[0].strip()
    if len(raw) < 2 or len(raw) > 80:
        return False
    low = raw.lower()
    if low in _GARBAGE_CITY_TOKENS or any(token in low for token in _GARBAGE_CITY_TOKENS):
        return False
    if _YEAR_LIKE.match(raw):
        return False
    return True


def _is_plausible_house_number(value: str | None) -> bool:
    raw = _text(value)
    if not raw:
        return False
    if len(raw) > 10 or re.fullmatch(r"\d{6,}", raw):
        return False
    return bool(_HOUSE_NUMBER.match(raw))


def _is_plausible_country(value: str | None) -> bool:
    raw = _text(value)
    if not raw or len(raw) > 64 or "\n" in raw:
        return False
    low = raw.lower()
    return low in {
        "deutschland",
        "germany",
        "polen",
        "polska",
        "poland",
        "österreich",
        "osterreich",
        "schweiz",
        "niemcy",
    } or len(raw.split()) <= 3


def _sanitize_address_payload(payload: dict[str, str | None]) -> dict[str, str | None]:
    out = dict(payload)
    if not _is_plausible_street(out.get("contractor_street")):
        out["contractor_street"] = None
    if not _is_plausible_house_number(out.get("contractor_house_number")):
        out["contractor_house_number"] = None
    if not _is_plausible_postal_code(out.get("contractor_postal_code")):
        out["contractor_postal_code"] = None
    if not _is_plausible_city(out.get("contractor_city")):
        out["contractor_city"] = None
    if not _is_plausible_country(out.get("contractor_country")):
        out["contractor_country"] = None
    return out


def _looks_like_recipient_address(payload: dict[str, str | None]) -> bool:
    plz = _text(payload.get("contractor_postal_code"))
    city = _text(payload.get("contractor_city")).lower()
    street = _text(payload.get("contractor_street")).lower()
    for sig in _RECIPIENT_ADDRESS_SIGNATURES:
        if len(sig) == 2 and plz == sig[0] and city.startswith(sig[1]):
            return True
        if len(sig) == 1 and sig[0] in f"{street} {city} {plz}":
            return True
    if plz == "06901" and any(token in city for token in _MANDANT_CITY_TOKENS):
        return True
    if any(token in street for token in ("heidestr", "anlagenservice")):
        return True
    return False


def _address_bundle_usable(payload: dict[str, str | None]) -> bool:
    if _looks_like_recipient_address(payload):
        return False
    has_street = _text(payload.get("contractor_street"))
    has_plz = _text(payload.get("contractor_postal_code"))
    has_city = _text(payload.get("contractor_city"))
    if has_street and has_plz and has_city:
        return True
    if has_street and has_city and _text(payload.get("contractor_house_number")):
        return True
    return False


def _address_from_invoice_row(row: DocumentInvoice) -> tuple[dict[str, str | None], str]:
    sender = _sanitize_address_payload(
        {
            "contractor_street": _text(row.sender_street) or None,
            "contractor_house_number": _text(row.sender_hausnr) or None,
            "contractor_postal_code": _text(row.sender_plz) or None,
            "contractor_city": _text(row.sender_city) or None,
            "contractor_country": _text(row.sender_country) or None,
        }
    )
    if _text(sender["contractor_street"]) or (
        _text(sender["contractor_postal_code"]) and _text(sender["contractor_city"])
    ):
        return sender, "invoice_sender_fields"

    party = _extract_invoice_party_fields(row.invoices_text_original or row.invoice_text_german)
    ocr = _sanitize_address_payload(
        {
            "contractor_street": _text(party.get("sender_street")) or None,
            "contractor_house_number": _text(party.get("sender_hausnr")) or None,
            "contractor_postal_code": _text(party.get("sender_plz")) or None,
            "contractor_city": _text(party.get("sender_city")) or None,
            "contractor_country": _text(party.get("sender_country")) or None,
        }
    )
    return ocr, "invoice_ocr_party"


def _address_score(payload: dict[str, str | None], *, source: str) -> int:
    score = 0
    if _text(payload.get("contractor_street")):
        score += 4
    if _text(payload.get("contractor_postal_code")):
        score += 2
    if _text(payload.get("contractor_city")):
        score += 2
    if _text(payload.get("contractor_house_number")):
        score += 1
    if _text(payload.get("contractor_country")):
        score += 1
    if source == "invoice_sender_fields":
        score += 2
    return score


def _pick_best_invoice_address(
    rows: list[DocumentInvoice],
) -> tuple[DocumentInvoice | None, dict[str, str | None], str | None]:
    best_row: DocumentInvoice | None = None
    best_payload: dict[str, str | None] = {}
    best_source: str | None = None
    best_score = -1
    best_date = None

    for row in rows:
        if _looks_like_accounting_sender(row):
            continue
        payload, source = _address_from_invoice_row(row)
        if not _address_bundle_usable(payload):
            continue
        score = _address_score(payload, source=source)
        if score <= 0:
            continue
        row_date = row.invoice_date
        if score > best_score or (score == best_score and (best_date is None or (row_date and row_date > best_date))):
            best_row = row
            best_payload = payload
            best_source = source
            best_score = score
            best_date = row_date
    return best_row, best_payload, best_source


def _fields_to_update(contractor: Contractor, source: dict[str, str | None]) -> dict[str, str]:
    updates: dict[str, str] = {}
    for field in ADDRESS_FIELDS:
        current = _text(getattr(contractor, field))
        proposed = _text(source.get(field))
        if not current and proposed:
            updates[field] = proposed
    return updates


def _append_audit_note(existing: str | None, addition: str) -> str:
    base = _text(existing)
    if not base:
        return addition
    return f"{base}\n\n{addition}"


def backfill(
    *,
    apply: bool = False,
    contractor_id: UUID | None = None,
    limit: int | None = None,
    verbose: bool = False,
) -> dict[str, int]:
    stats = {
        "contractors_scanned": 0,
        "contractors_missing_address": 0,
        "contractors_with_invoice_source": 0,
        "contractors_updated": 0,
        "fields_updated": 0,
        "contractors_skipped_no_source": 0,
        "contractors_skipped_no_changes": 0,
    }

    with SessionLocal() as db:
        stmt = select(Contractor).where(Contractor.deleted_at.is_(None))
        if contractor_id is not None:
            stmt = stmt.where(Contractor.id == contractor_id)
        stmt = stmt.order_by(Contractor.contractor_name_normalized.asc())
        if limit is not None:
            stmt = stmt.limit(limit)

        contractors = db.execute(stmt).scalars().all()
        for contractor in contractors:
            stats["contractors_scanned"] += 1
            if not _contractor_missing_address(contractor):
                continue
            stats["contractors_missing_address"] += 1

            invoice_rows = db.execute(
                select(DocumentInvoice)
                .where(
                    DocumentInvoice.deleted_at.is_(None),
                    DocumentInvoice.sender_type == "subunternehmer",
                    DocumentInvoice.sender_reference_id == str(contractor.id),
                )
                .order_by(desc(DocumentInvoice.invoice_date), desc(DocumentInvoice.updated_at))
            ).scalars().all()

            if not invoice_rows:
                stats["contractors_skipped_no_source"] += 1
                if verbose:
                    print(
                        f"skip_no_invoices contractor={contractor.id} "
                        f"name={contractor.contractor_name}/{contractor.contractor_first_name or ''}"
                    )
                continue

            source_row, source_address, source_kind = _pick_best_invoice_address(invoice_rows)
            if source_row is None or not source_address:
                stats["contractors_skipped_no_source"] += 1
                if verbose:
                    print(
                        f"skip_no_usable_address contractor={contractor.id} "
                        f"name={contractor.contractor_name} invoices={len(invoice_rows)}"
                    )
                continue

            updates = _fields_to_update(contractor, source_address)
            if not updates:
                stats["contractors_skipped_no_changes"] += 1
                if verbose:
                    print(
                        f"skip_no_missing_fields contractor={contractor.id} "
                        f"name={contractor.contractor_name} source_invoice={source_row.invoice_nr}"
                    )
                continue

            stats["contractors_with_invoice_source"] += 1
            stats["fields_updated"] += len(updates)

            audit = (
                f"[{datetime.now(UTC).isoformat()}] source=backfill_contractor_address_from_invoices\n"
                f"- invoice_id={source_row.id}\n"
                f"- invoice_nr={source_row.invoice_nr or '-'}\n"
                f"- invoice_date={source_row.invoice_date or '-'}\n"
                f"- address_source={source_kind or '-'}\n"
                f"- updated_fields={', '.join(sorted(updates))}"
            )

            if verbose or not apply:
                print(
                    f"{'APPLY' if apply else 'DRY-RUN'} contractor={contractor.id} "
                    f"name={contractor.contractor_name}/{contractor.contractor_first_name or ''} "
                    f"invoice={source_row.invoice_nr or source_row.id} "
                    f"source={source_kind} updates={updates}"
                )

            if apply:
                for field, value in updates.items():
                    setattr(contractor, field, value)
                contractor.contractor_notes = _append_audit_note(contractor.contractor_notes, audit)
                stats["contractors_updated"] += 1

        if apply:
            db.commit()

    return stats


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Persist updates (default: dry-run)")
    parser.add_argument("--contractor-id", type=UUID, default=None, help="Limit to one contractor UUID")
    parser.add_argument("--limit", type=int, default=None, help="Limit number of contractors scanned")
    parser.add_argument("--verbose", action="store_true", help="Print per-contractor decisions")
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    stats = backfill(
        apply=bool(args.apply),
        contractor_id=args.contractor_id,
        limit=args.limit,
        verbose=bool(args.verbose),
    )
    mode = "APPLIED" if args.apply else "DRY-RUN"
    print(f"{mode}: {stats}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
