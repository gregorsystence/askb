#!/usr/bin/env python3
"""Standalone DB repair: invoice sender/recipient/mandant + optional text backfill.

Usage:
  python scripts/repair_invoice_data_standalone.py                         # audit
  python scripts/repair_invoice_data_standalone.py --apply                 # write fixes
  python scripts/repair_invoice_data_standalone.py --apply --backfill-text # OCR/text layer backfill
  python scripts/repair_invoice_data_standalone.py --apply --reextract-amounts # amounts from invoice text
  python scripts/repair_invoice_data_standalone.py --apply --reextract-fields   # nr/sender/currency/amounts from text
  python scripts/repair_invoice_data_standalone.py --apply --backfill-text --force-backfill-text --reextract-fields
"""
from __future__ import annotations

import json
import re
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from mandant_fuzzy_match_lib import resolve_mandant_recipient_fuzzy

from sqlalchemy import select

from app.core.db import SessionLocal
from app.models.contractor import Contractor
from app.models.contractor_contact import ContractorContact
from app.models.document_invoice import DocumentInvoice
from app.models.mandant import Mandant
from app.services.email_stage import _extract_invoice_party_fields
from app.services.matchers.invoice_bool import (
    extract_invoice_number_hint,
    looks_like_recipient_label_garbage,
    mandant_recipient_db_fields,
    resolve_invoice_currency,
)
from app.services.invoice_amount_extract import (
    extract_invoice_amount_breakdown,
    normalize_invoice_amounts,
    text_has_pln_without_eur,
)
from app.services.money_parse import parse_money_decimal

CONTACT_NAME_MARKERS = (
    "biuro rachunkowe",
    "biuro.gargala",
    "fakturownia",
)

SHARED_ACCOUNTING_EMAILS = frozenset(
    {
        "rachunkowe.biuro.em@gmail.com",
        "noreply@fakturownia.pl",
    }
)


def _norm_token(value: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(value or "").strip().lower())


def _invoice_text(row: DocumentInvoice) -> str:
    return "\n".join(
        p.strip()
        for p in (
            str(row.invoices_text_original or ""),
            str(row.invoice_text_german or ""),
        )
        if p and p.strip()
    )


def _looks_like_contact_sender(row: DocumentInvoice, contact: ContractorContact | None) -> bool:
    name = str(row.sender_name or "").lower()
    company = str(row.sender_company or "").lower()
    if any(m in name or m in company for m in CONTACT_NAME_MARKERS):
        return True
    if contact is None:
        return False
    contact_last = str(contact.last_name or "").strip().lower()
    if contact_last and contact_last in name and contact_last != company:
        return True
    return False


def _contractor_from_reference(db, ref: str | None) -> Contractor | None:
    if not ref:
        return None
    try:
        ref_uuid = UUID(str(ref))
    except ValueError:
        return None
    contractor = db.get(Contractor, ref_uuid)
    if contractor and contractor.deleted_at is None:
        return contractor
    contact = db.get(ContractorContact, ref_uuid)
    if contact and contact.deleted_at is None and contact.contractor_id:
        return db.get(Contractor, contact.contractor_id)
    return None


def _contractor_from_email(db, email: str | None) -> tuple[Contractor | None, ContractorContact | None]:
    addr = str(email or "").strip().lower()
    if not addr or "@" not in addr:
        return None, None
    contacts = db.execute(
        select(ContractorContact).where(
            ContractorContact.deleted_at.is_(None),
            ContractorContact.email.is_not(None),
        )
    ).scalars().all()
    hits = [c for c in contacts if str(c.email or "").strip().lower() == addr]
    if len(hits) == 1 and hits[0].contractor_id:
        contractor = db.get(Contractor, hits[0].contractor_id)
        if contractor and contractor.deleted_at is None:
            return contractor, hits[0]
    contractors = db.execute(
        select(Contractor).where(
            Contractor.deleted_at.is_(None),
            Contractor.contractor_email.is_not(None),
        )
    ).scalars().all()
    for contractor in contractors:
        if str(contractor.contractor_email or "").strip().lower() == addr:
            return contractor, None
    if len(hits) == 1:
        contractor = db.get(Contractor, hits[0].contractor_id) if hits[0].contractor_id else None
        return contractor, hits[0]
    return None, hits[0] if hits else None


def _extract_sender_section(text: str) -> str:
    """SPRZEDAWCA / Rechnungsteller block only — avoids false hits from recipient/German body."""
    blob = str(text or "")
    if not blob.strip():
        return ""
    stop_tokens = (
        "Auftraggeber",
        "Rechnungsempfänger",
        "Rechnungsempfaenger",
        "Leistungsempfänger",
        "Nabywca",
        "Odbiorca",
        "Beschreibung",
        "Rechnungsbetrag",
        "IBAN",
    )
    stop_pattern = "|".join(re.escape(token) for token in stop_tokens)
    sender_match = re.search(
        rf"(?:Auftragnehmer|Rechnungsteller|Leistungserbringer|Sprzedawca|Wystawca|Verkäufer|Verkaeufer)\s*:?\s*(.+?)(?=(?:{stop_pattern})\s*:|$)",
        blob,
        flags=re.I | re.S,
    )
    return sender_match.group(1).strip() if sender_match else ""


def _contractor_from_invoice_text(
    db,
    text: str,
    party: dict | None = None,
) -> Contractor | None:
    party = party or _extract_invoice_party_fields(text)
    seller_blob = " ".join(
        filter(
            None,
            [
                str(party.get("sender_company") or ""),
                _extract_sender_section(text),
            ],
        )
    ).lower()
    if not seller_blob.strip():
        return None
    seller_norm = _norm_token(seller_blob)
    hint = str(party.get("sender_company") or "").lower()
    contractors = db.execute(select(Contractor).where(Contractor.deleted_at.is_(None))).scalars().all()
    best: Contractor | None = None
    best_score = 0
    min_norm_len = 5
    for contractor in contractors:
        score = 0
        name = str(contractor.contractor_name or "").strip()
        first = str(contractor.contractor_first_name or "").strip()
        name_norm = _norm_token(name)
        first_norm = _norm_token(first)
        if not name_norm:
            continue
        if len(name_norm) >= min_norm_len:
            if name_norm in seller_norm:
                score += 5
            if name.lower() in seller_blob:
                score += 4
        elif re.search(rf"\b{re.escape(name.lower())}\b", hint):
            score += 8
        if first_norm and len(first_norm) >= min_norm_len and first_norm in seller_norm:
            score += 2
        if first and first.lower() in seller_blob and name.lower() in seller_blob:
            score += 2
        if score > best_score:
            best_score = score
            best = contractor
    return best if best_score >= 4 else None


def _email_is_ambiguous(db, email: str | None) -> bool:
    addr = str(email or "").strip().lower()
    if not addr:
        return False
    if addr in SHARED_ACCOUNTING_EMAILS:
        return True
    contacts = db.execute(
        select(ContractorContact).where(
            ContractorContact.deleted_at.is_(None),
            ContractorContact.email.is_not(None),
        )
    ).scalars().all()
    hits = [c for c in contacts if str(c.email or "").strip().lower() == addr]
    return len(hits) > 1


def _resolve_contractor(
    db,
    row: DocumentInvoice,
    text: str,
    party: dict,
    contact: ContractorContact | None,
) -> tuple[Contractor | None, str]:
    """Ref-first; invoice text only when ref missing, contact-sender, or shared accounting email."""
    from_ref = _contractor_from_reference(db, row.sender_reference_id)
    from_text = _contractor_from_invoice_text(db, text, party)
    ambiguous_email = _email_is_ambiguous(db, row.sender_email)
    contact_sender = _looks_like_contact_sender(row, contact)
    ref_missing = not str(row.sender_reference_id or "").strip()

    use_text = False
    if from_text is not None:
        if ref_missing or from_ref is None or contact_sender or ambiguous_email:
            use_text = True
    if use_text:
        reason = "invoice_text"
        if from_ref is not None and from_text is not None and from_text.id != from_ref.id:
            reason = "invoice_text_override_ref"
        return from_text, reason
    if from_ref is not None:
        return from_ref, "sender_reference_id"
    if from_text is not None:
        return from_text, "invoice_text"
    from_email, _contact = _contractor_from_email(db, row.sender_email)
    if from_email is not None:
        return from_email, "sender_email"
    return None, "unresolved"


def _sender_needs_fix(row: DocumentInvoice, contractor: Contractor, contact: ContractorContact | None) -> bool:
    if _sender_address_garbage(row):
        return True
    company = str(contractor.contractor_name or "").strip()
    if str(row.sender_reference_id or "") != str(contractor.id):
        return True
    if str(row.sender_company or "").strip().lower() != company.lower():
        return True
    if _looks_like_contact_sender(row, contact):
        return True
    sender_name = str(row.sender_name or "").strip()
    if not sender_name:
        return True
    if sender_name.lower() == company.lower():
        return False
    if "@" in sender_name and sender_name.lower() != company.lower():
        return True
    # Person/display name instead of contractor master name
    if contact and contact.last_name and str(contact.last_name).lower() in sender_name.lower():
        return True
    if company.lower() not in sender_name.lower() and sender_name.lower() != company.lower():
        return True
    return False


def _sanitized_ocr_party(party: dict | None) -> dict:
    out = dict(party or {})
    if looks_like_recipient_label_garbage(out.get("recipient_company")):
        out["recipient_company"] = None
    return out


def _apply_sender(row: DocumentInvoice, contractor: Contractor) -> None:
    row.sender_reference_id = str(contractor.id)
    row.sender_name = contractor.contractor_name
    row.sender_firstname = contractor.contractor_first_name
    row.sender_company = contractor.contractor_name
    if contractor.contractor_street:
        row.sender_street = contractor.contractor_street
    if contractor.contractor_house_number:
        row.sender_hausnr = contractor.contractor_house_number
    if contractor.contractor_postal_code:
        row.sender_plz = contractor.contractor_postal_code
    if contractor.contractor_city:
        row.sender_city = contractor.contractor_city
    if contractor.contractor_country:
        row.sender_country = contractor.contractor_country
    if contractor.contractor_email and (
        not row.sender_email or "fakturownia" in str(row.sender_email).lower() or "biuro" in str(row.sender_email).lower()
    ):
        row.sender_email = contractor.contractor_email


def _clear_recipient_fields(row: DocumentInvoice) -> None:
    row.mandant_id = None
    row.mandant_contact_id = None
    row.recipient_company = None
    row.recipient_street = None
    row.recipient_hausnr = None
    row.recipient_plz = None
    row.recipient_city = None
    row.recipient_country = None
    row.recipient_name = None
    row.recipient_firstname = None


def _recipient_has_garbage(row: DocumentInvoice) -> bool:
    return looks_like_recipient_label_garbage(row.recipient_company) or looks_like_recipient_label_garbage(
        row.recipient_name
    )


def _backfill_invoice_text(db, row: DocumentInvoice) -> tuple[str | None, str | None]:
    from app.services import document_file_resolver as file_resolver
    from app.services.text_extraction import extract_text_from_pdf_bytes, vision_ocr_and_extract

    resolved = file_resolver.resolve_invoice_file(db, row)
    if not resolved.path or not resolved.exists:
        return None, None
    pdf_bytes = resolved.path.read_bytes()
    original = (extract_text_from_pdf_bytes(pdf_bytes) or "").strip()
    german = original
    if not original:
        vision = vision_ocr_and_extract(pdf_bytes, resolved.display_filename or row.original_filename or "invoice.pdf")
        original = (vision.ocr_text_polish or "").strip()
        german = (vision.translation_de or original or "").strip()
    if not original and not german:
        return None, None
    return original[:20000] or None, german[:20000] or None


def _apply_recipient(row: DocumentInvoice, mandant: Mandant, recipient_db: dict) -> None:
    row.mandant_id = mandant.id
    row.recipient_company = recipient_db.get("recipient_company")
    row.recipient_street = recipient_db.get("recipient_street")
    row.recipient_hausnr = recipient_db.get("recipient_hausnr")
    row.recipient_plz = recipient_db.get("recipient_plz")
    row.recipient_city = recipient_db.get("recipient_city")
    row.recipient_country = recipient_db.get("recipient_country")
    text_low = _invoice_text(row).lower()
    if row.recipient_name and str(row.recipient_name).lower() not in text_low:
        row.recipient_name = None
    if row.recipient_firstname and str(row.recipient_firstname).lower() not in text_low:
        row.recipient_firstname = None
    row.mandant_contact_id = None


def _sender_address_garbage(row: DocumentInvoice) -> bool:
    street = str(row.sender_street or "").lower()
    for token in ("seite", "e-mail", "email-adresse", "rechnung für", "ausstellungsdatum", "die rechnung"):
        if token in street:
            return True
    city = str(row.sender_city or "").lower()
    if city in {"razem eur", "eur", "pln"} or "razem" in city:
        return True
    plz = str(row.sender_plz or "").strip()
    if plz and re.fullmatch(r"20\d{2}", plz):
        return True
    return False


def _invoice_text_suspect(row: DocumentInvoice, text: str) -> bool:
    low = str(text or "").lower()
    if not low.strip():
        return True
    if "urząd skarbowy" in low or "urzad skarbowy" in low:
        return True
    if "wniosek o przyznanie" in low:
        return True
    if "bedienungsanleitung" in low and "ksef" in low:
        return True
    nr = str(row.invoice_nr or "").strip()
    if nr.isdigit() and len(nr) >= 9:
        return True
    return False


def _invoice_nr_missing_or_garbage(row: DocumentInvoice) -> bool:
    nr = str(row.invoice_nr or "").strip()
    if not nr:
        return True
    if nr.isdigit() and len(nr) >= 9:
        return True
    return False


def _fields_need_reextract(row: DocumentInvoice, text: str) -> bool:
    if _invoice_nr_missing_or_garbage(row):
        return True
    if _sender_address_garbage(row):
        return True
    if text_has_pln_without_eur(text) and str(row.currency or "EUR").upper() != "PLN":
        return True
    if _amounts_missing_or_zero(row):
        return True
    gross = _as_decimal(row.value_gross_euro)
    net = _as_decimal(row.value_net_euro)
    vat = _as_decimal(row.value_vat_euro)
    if gross is not None and net is not None and vat is not None and vat == Decimal("0") and gross == net:
        if text_has_pln_without_eur(text):
            return True
    return False


def _party_sender_value_is_usable(key: str, value: Any) -> bool:
    text = str(value or "").strip()
    if not text:
        return False
    low = text.lower()
    garbage = ("steuernummer", "regon", "usługi", "uslugi", "sprzedawca", "nabywca", "seite", "e-mail")
    if any(token in low for token in garbage):
        return False
    if key == "sender_company" and len(text) < 4:
        return False
    return True


def _sender_updates_from_contractor(contractor: Contractor) -> dict:
    return {
        "sender_reference_id": str(contractor.id),
        "sender_name": contractor.contractor_name,
        "sender_firstname": contractor.contractor_first_name,
        "sender_company": contractor.contractor_name,
        "sender_street": contractor.contractor_street,
        "sender_hausnr": contractor.contractor_house_number,
        "sender_plz": contractor.contractor_postal_code,
        "sender_city": contractor.contractor_city,
        "sender_country": contractor.contractor_country,
        "sender_email": contractor.contractor_email,
    }


def _reextract_fields_from_text(db, row: DocumentInvoice, text: str) -> dict:
    updates: dict = {}
    party = _sanitized_ocr_party(_extract_invoice_party_fields(text))
    nr = extract_invoice_number_hint(text, db=db)
    if nr and _invoice_nr_missing_or_garbage(row):
        updates["invoice_nr"] = nr
    currency_decision = resolve_invoice_currency(
        entity_kind=row.sender_type,
        sender_country=row.sender_country or party.get("sender_country"),
        mandant_country=row.recipient_country,
        text=text,
    )
    currency = str(currency_decision.get("currency") or "EUR").upper()
    preferred = "pln" if currency == "PLN" else None
    breakdown = extract_invoice_amount_breakdown(text, preferred_currency=preferred, db=db)
    updates["currency"] = currency
    for src_key, dst_key in (
        ("gross", "value_gross_euro"),
        ("net", "value_net_euro"),
        ("vat", "value_vat_euro"),
        ("vat_percent", "value_vat_percent"),
    ):
        if breakdown.get(src_key) is not None:
            updates[dst_key] = breakdown.get(src_key)
    if breakdown.get("tax_exchange") is not None:
        updates["tax_exchange"] = breakdown.get("tax_exchange")
    if _sender_address_garbage(row):
        if row.sender_type == "subunternehmer" and row.sender_reference_id:
            contractor = _contractor_from_reference(db, row.sender_reference_id)
            if contractor is not None:
                updates.update({k: v for k, v in _sender_updates_from_contractor(contractor).items() if v})
        elif row.sender_type == "lieferant" and row.sender_reference_id:
            from app.models.supplier import Supplier

            supplier = db.get(Supplier, UUID(str(row.sender_reference_id)))
            if supplier and supplier.deleted_at is None:
                updates.update(
                    {
                        k: v
                        for k, v in {
                            "sender_company": supplier.company or supplier.name,
                            "sender_name": supplier.name,
                            "sender_firstname": supplier.first_name,
                            "sender_street": supplier.street,
                            "sender_hausnr": supplier.house_number,
                            "sender_plz": supplier.postal_code,
                            "sender_city": supplier.city,
                            "sender_country": supplier.country,
                            "sender_email": supplier.email,
                        }.items()
                        if v
                    }
                )
        else:
            for key in (
                "sender_company",
                "sender_name",
                "sender_firstname",
                "sender_street",
                "sender_hausnr",
                "sender_plz",
                "sender_city",
                "sender_country",
                "sender_email",
            ):
                val = party.get(key)
                if _party_sender_value_is_usable(key, val):
                    updates[key] = val
    return updates


def _apply_reextracted_fields(row: DocumentInvoice, updates: dict) -> None:
    for key, value in updates.items():
        if hasattr(row, key):
            setattr(row, key, value)


def _amounts_missing_or_zero(row: DocumentInvoice) -> bool:
    gross = _as_decimal(row.value_gross_euro)
    net = _as_decimal(row.value_net_euro)
    vat = _as_decimal(row.value_vat_euro)
    return all(value is None or value == Decimal("0") for value in (gross, net, vat))


def _amount_fields_from_breakdown(breakdown: dict, row: DocumentInvoice) -> dict:
    if not breakdown.get("gross"):
        return {}
    return {
        "value_gross_euro": breakdown.get("gross"),
        "value_net_euro": breakdown.get("net"),
        "value_vat_euro": breakdown.get("vat"),
        "value_vat_percent": breakdown.get("vat_percent"),
        "tax_exchange": breakdown.get("tax_exchange"),
        "currency": row.currency,
    }


def _amount_snapshot(row: DocumentInvoice) -> dict:
    legacy_total = getattr(row, "value_euro", None)
    return {
        "value_gross_euro": row.value_gross_euro,
        "value_net_euro": row.value_net_euro,
        "value_vat_euro": row.value_vat_euro,
        "value_vat_percent": row.value_vat_percent,
        "tax_exchange": row.tax_exchange,
        "currency": row.currency,
        "_legacy_value_euro": legacy_total,
    }


def _as_decimal(value) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return value
    return parse_money_decimal(value)


def _money_eq(left, right) -> bool:
    left_dec = _as_decimal(left)
    right_dec = _as_decimal(right)
    if left_dec is None and right_dec is None:
        return True
    if left_dec is None or right_dec is None:
        return False
    return left_dec == right_dec


def _amounts_need_fix(row: DocumentInvoice, normalized: dict) -> bool:
    money_keys = ("value_gross_euro", "value_net_euro", "value_vat_euro", "value_vat_percent")
    for key in money_keys:
        if not _money_eq(getattr(row, key, None), normalized.get(key)):
            return True
    if normalized.get("validation_flags"):
        return True
    return False


def _json_default(value):
    if isinstance(value, Decimal):
        return str(value)
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def _apply_amounts(row: DocumentInvoice, normalized: dict) -> None:
    row.value_gross_euro = normalized.get("value_gross_euro")
    row.value_net_euro = normalized.get("value_net_euro")
    row.value_vat_euro = normalized.get("value_vat_euro")
    row.value_vat_percent = normalized.get("value_vat_percent")
    if normalized.get("validation_flags"):
        row.tax_exchange = bool(normalized.get("tax_exchange"))
    if normalized.get("currency"):
        row.currency = normalized.get("currency")


def repair(*, apply: bool = False) -> dict:
    stats = {
        "scanned": 0,
        "sender_fixed": 0,
        "recipient_fixed": 0,
        "amount_fixed": 0,
        "mandant_id_corrected": 0,
        "mandant_cleared": 0,
        "unresolved_sender": 0,
        "no_text": 0,
        "text_backfilled": 0,
        "ambiguous_mandant": 0,
        "recipient_garbage_cleared": 0,
        "invoice_nr_fixed": 0,
        "sender_fields_fixed": 0,
        "currency_fixed": 0,
        "issues": [],
    }
    backfill_text = "--backfill-text" in sys.argv
    force_backfill_text = "--force-backfill-text" in sys.argv
    reextract_amounts = "--reextract-amounts" in sys.argv
    reextract_fields = reextract_amounts or "--reextract-fields" in sys.argv
    with SessionLocal() as db:
        rows = db.execute(
            select(DocumentInvoice).where(
                DocumentInvoice.deleted_at.is_(None),
            )
        ).scalars().all()

        for row in rows:
            stats["scanned"] += 1
            text = _invoice_text(row)
            if (not text.strip() or (force_backfill_text and _invoice_text_suspect(row, text))) and backfill_text and apply:
                original, german = _backfill_invoice_text(db, row)
                if original or german:
                    row.invoices_text_original = original
                    row.invoice_text_german = german or original
                    text = _invoice_text(row)
                    stats["text_backfilled"] += 1
            if not text.strip():
                stats["no_text"] += 1
                stats["issues"].append(
                    {
                        "invoice_nr": row.invoice_nr,
                        "id": str(row.id),
                        "kind": "no_text",
                    }
                )
                if _recipient_has_garbage(row) or (row.recipient_company and not row.mandant_id):
                    stats["issues"].append(
                        {
                            "invoice_nr": row.invoice_nr,
                            "id": str(row.id),
                            "kind": "recipient_garbage",
                            "before": {"recipient_company": row.recipient_company, "mandant_id": str(row.mandant_id) if row.mandant_id else None},
                            "after": {"recipient_company": None, "mandant_id": None},
                        }
                    )
                    if apply:
                        _clear_recipient_fields(row)
                    stats["recipient_garbage_cleared"] += 1
                continue
            party = _sanitized_ocr_party(_extract_invoice_party_fields(text))
            _, contact_from_email = _contractor_from_email(db, row.sender_email)
            contractor, reason = (None, "not_subunternehmer")
            sender_changed = False
            if row.sender_type == "subunternehmer":
                contractor, reason = _resolve_contractor(db, row, text, party, contact_from_email)
            if contractor is not None and _sender_needs_fix(row, contractor, contact_from_email):
                issue = {
                    "invoice_nr": row.invoice_nr,
                    "id": str(row.id),
                    "kind": "sender",
                    "before": {
                        "sender_name": row.sender_name,
                        "sender_company": row.sender_company,
                        "sender_reference_id": row.sender_reference_id,
                    },
                    "after": {
                        "sender_name": contractor.contractor_name,
                        "sender_company": contractor.contractor_name,
                        "sender_reference_id": str(contractor.id),
                    },
                    "reason": reason,
                }
                stats["issues"].append(issue)
                if apply:
                    _apply_sender(row, contractor)
                stats["sender_fixed"] += 1
                sender_changed = True
            elif row.sender_type == "subunternehmer" and contractor is None:
                stats["unresolved_sender"] += 1
                stats["issues"].append(
                    {
                        "invoice_nr": row.invoice_nr,
                        "id": str(row.id),
                        "kind": "sender_unresolved",
                        "sender_name": row.sender_name,
                        "sender_email": row.sender_email,
                    }
                )

            validated_mandant, recipient_db, meta = resolve_mandant_recipient_fuzzy(
                db,
                invoice_text=text,
            )
            current_mandant = db.get(Mandant, row.mandant_id) if row.mandant_id else None
            recipient_wrong = False
            if validated_mandant is not None:
                recipient_db = mandant_recipient_db_fields(validated_mandant)
                recipient_wrong = (
                    row.mandant_id != validated_mandant.id
                    or str(row.recipient_company or "").strip() != str(validated_mandant.company_name or "").strip()
                    or str(row.recipient_street or "").strip() != str(recipient_db.get("recipient_street") or "").strip()
                )
            elif row.mandant_id is not None:
                recipient_wrong = True

            if validated_mandant is not None and recipient_wrong:
                if meta.get("ambiguous"):
                    stats["ambiguous_mandant"] += 1
                issue = {
                    "invoice_nr": row.invoice_nr,
                    "id": str(row.id),
                    "kind": "recipient",
                    "before": {
                        "mandant_id": str(row.mandant_id) if row.mandant_id else None,
                        "recipient_company": row.recipient_company,
                        "mandant_name_before": current_mandant.company_name if current_mandant else None,
                    },
                    "after": {
                        "mandant_id": str(validated_mandant.id),
                        "recipient_company": recipient_db.get("recipient_company"),
                    },
                    "match_meta": meta,
                }
                stats["issues"].append(issue)
                if apply:
                    if row.mandant_id != validated_mandant.id:
                        stats["mandant_id_corrected"] += 1
                    _apply_recipient(row, validated_mandant, recipient_db)
                stats["recipient_fixed"] += 1
            elif validated_mandant is None and row.mandant_id is not None:
                issue = {
                    "invoice_nr": row.invoice_nr,
                    "id": str(row.id),
                    "kind": "mandant_cleared",
                    "mandant_id": str(row.mandant_id),
                    "recipient_company": row.recipient_company,
                }
                stats["issues"].append(issue)
                if apply:
                    _clear_recipient_fields(row)
                stats["mandant_cleared"] += 1
                stats["recipient_fixed"] += 1
            elif validated_mandant is None and (
                _recipient_has_garbage(row) or (row.recipient_company and not row.mandant_id)
            ):
                issue = {
                    "invoice_nr": row.invoice_nr,
                    "id": str(row.id),
                    "kind": "recipient_garbage",
                    "before": {
                        "recipient_company": row.recipient_company,
                        "mandant_id": str(row.mandant_id) if row.mandant_id else None,
                    },
                    "after": {"recipient_company": None, "mandant_id": None},
                }
                stats["issues"].append(issue)
                if apply:
                    _clear_recipient_fields(row)
                stats["recipient_garbage_cleared"] += 1
                stats["recipient_fixed"] += 1

            if text.strip() and reextract_fields and _fields_need_reextract(row, text):
                extracted = _reextract_fields_from_text(db, row, text)
                if extracted:
                    before = {
                        "invoice_nr": row.invoice_nr,
                        "currency": row.currency,
                        "sender_company": row.sender_company,
                        "sender_street": row.sender_street,
                        "value_gross_euro": row.value_gross_euro,
                        "value_net_euro": row.value_net_euro,
                        "value_vat_euro": row.value_vat_euro,
                    }
                    changed = False
                    if extracted.get("invoice_nr") and str(extracted.get("invoice_nr")) != str(row.invoice_nr or ""):
                        changed = True
                        stats["invoice_nr_fixed"] += 1
                    if extracted.get("currency") and str(extracted.get("currency")) != str(row.currency or ""):
                        changed = True
                        stats["currency_fixed"] += 1
                    sender_keys = (
                        "sender_company",
                        "sender_name",
                        "sender_street",
                        "sender_plz",
                        "sender_city",
                    )
                    if any(extracted.get(k) and str(extracted.get(k)) != str(getattr(row, k, "") or "") for k in sender_keys):
                        changed = True
                        stats["sender_fields_fixed"] += 1
                    amount_input = {**_amount_snapshot(row), **extracted}
                    normalized = normalize_invoice_amounts(amount_input, currency=extracted.get("currency"), text=text)
                    if _amounts_need_fix(row, normalized):
                        changed = True
                        stats["amount_fixed"] += 1
                        extracted.update(
                            {
                                k: normalized.get(k)
                                for k in (
                                    "value_gross_euro",
                                    "value_net_euro",
                                    "value_vat_euro",
                                    "value_vat_percent",
                                    "tax_exchange",
                                    "currency",
                                )
                            }
                        )
                    if changed:
                        stats["issues"].append(
                            {
                                "invoice_nr": row.invoice_nr,
                                "id": str(row.id),
                                "kind": "reextract_fields",
                                "before": before,
                                "after": {k: extracted.get(k, before.get(k)) for k in before},
                            }
                        )
                        if apply:
                            _apply_reextracted_fields(row, extracted)

            amount_input = _amount_snapshot(row)
            if text.strip() and reextract_amounts and not reextract_fields:
                extracted = _amount_fields_from_breakdown(
                    extract_invoice_amount_breakdown(text, db=db),
                    row,
                )
                if extracted:
                    amount_input = {**amount_input, **extracted}
            if not amount_input.get("value_gross_euro") and amount_input.get("_legacy_value_euro"):
                amount_input["value_gross_euro"] = amount_input["_legacy_value_euro"]
            normalized = normalize_invoice_amounts(amount_input)
            if _amounts_need_fix(row, normalized):
                stats["issues"].append(
                    {
                        "invoice_nr": row.invoice_nr,
                        "id": str(row.id),
                        "kind": "amount",
                        "before": {k: amount_input.get(k) for k in ("value_gross_euro", "value_net_euro", "value_vat_euro", "tax_exchange")},
                        "after": {k: normalized.get(k) for k in ("value_gross_euro", "value_net_euro", "value_vat_euro", "tax_exchange")},
                    }
                )
                if apply:
                    _apply_amounts(row, normalized)
                stats["amount_fixed"] += 1

            if not apply and (sender_changed or recipient_wrong):
                pass  # details in issues list

        if apply:
            db.commit()

    return stats


def main() -> None:
    apply = "--apply" in sys.argv
    max_passes = 5 if apply else 1
    last_stats: dict | None = None
    for pass_no in range(1, max_passes + 1):
        stats = repair(apply=apply)
        last_stats = stats
        mode = "APPLIED" if apply else "AUDIT"
        if apply and pass_no > 1:
            print(f"=== {mode} pass {pass_no} ===")
        else:
            print(f"=== {mode} ===")
        print(json.dumps({k: v for k, v in stats.items() if k != "issues"}, indent=2))
        print(f"issue_count={len(stats['issues'])}")
        if apply:
            changed = (
                stats.get("sender_fixed", 0)
                + stats.get("recipient_fixed", 0)
                + stats.get("amount_fixed", 0)
                + stats.get("invoice_nr_fixed", 0)
                + stats.get("sender_fields_fixed", 0)
                + stats.get("currency_fixed", 0)
                + stats.get("text_backfilled", 0)
            )
            if changed == 0:
                break
        if not apply:
            for issue in stats["issues"][:40]:
                print(json.dumps(issue, ensure_ascii=False, default=_json_default))
            if len(stats["issues"]) > 40:
                print(f"... and {len(stats['issues']) - 40} more")
            break
    if last_stats is None:
        return


if __name__ == "__main__":
    main()
