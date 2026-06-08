"""Script-only fuzzy mandant matching (typos in company/street, VAT/PLZ anchors).

Used by repair scripts — not wired into API/commit paths.
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.mandant import Mandant
from app.models.mandant_contact import MandantContact
from app.services.matchers.invoice_bool import mandant_recipient_db_fields

# Known VAT/NIP digits per mandant (not always in mandants table).
MANDANT_VAT_DIGITS: dict[str, set[str]] = {
    "1bf3cb31-13d2-47c2-aec5-0ffe9adc4a62": {"353882328"},  # ASKB Anlagenservice (Germany)
    "1a960a83-2d7d-4450-b057-43726dacbcb1": {"6161579379"},  # ASKB Sp. z o.o. (Poland, NIP)
}

_COMPANY_STOP = frozenset(
    {
        "askb",
        "spolka",
        "spółka",
        "ograniczona",
        "odpowiedzialnoscia",
        "ograniczoną",
        "odpowiedzialnością",
        "gmbh",
        "zoo",
        "z",
        "o",
    }
)


def _norm(value: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(value or "").strip().lower())


def _ratio(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


def _fuzzy_in_blob(needle: str | None, blob_norm: str, *, threshold: float = 0.78) -> bool:
    n = _norm(needle)
    if not n or not blob_norm:
        return False
    if n in blob_norm:
        return True
    if len(n) <= len(blob_norm):
        win = len(n)
        best = 0.0
        for i in range(0, max(1, len(blob_norm) - win + 1)):
            best = max(best, _ratio(n, blob_norm[i : i + win]))
        return best >= threshold
    return _ratio(n, blob_norm) >= threshold


def _extract_vat_digit_sets(text: str) -> set[str]:
    out: set[str] = set()
    for match in re.finditer(
        r"(?:DE[\s.\-]?|NIP[\s:\-]?|VAT[\s.\-]?(?:IN)?[\s:\-]?)?(\d{9,11})",
        text or "",
        flags=re.I,
    ):
        digits = re.sub(r"\D", "", match.group(1))
        if len(digits) >= 9:
            out.add(digits[-11:] if len(digits) > 11 else digits)
    return out


def _company_signature(company_name: str | None) -> set[str]:
    tokens = re.findall(r"[a-z0-9]{4,}", str(company_name or "").lower())
    return {t for t in tokens if t not in _COMPANY_STOP}


def find_best_mandant_fuzzy(db: Session, *, invoice_text: str) -> tuple[Mandant | None, dict[str, Any]]:
    text = str(invoice_text or "").strip()
    blob_norm = _norm(text)
    if not blob_norm:
        return None, {"score": 0, "reasons": [], "validated": False, "source": "fuzzy_no_text"}

    vat_digits = _extract_vat_digit_sets(text)
    mandants = db.execute(select(Mandant).where(Mandant.deleted_at.is_(None))).scalars().all()
    contacts = db.execute(select(MandantContact).where(MandantContact.deleted_at.is_(None))).scalars().all()
    contacts_by_mandant: dict[str, list[MandantContact]] = {}
    for contact in contacts:
        mid = str(contact.mandant_id or "").strip()
        if mid:
            contacts_by_mandant.setdefault(mid, []).append(contact)

    candidates: list[tuple[Mandant, int, list[str], bool]] = []
    for mandant in mandants:
        mid = str(mandant.id)
        score = 0
        reasons: list[str] = []
        strong = False

        known_vat = MANDANT_VAT_DIGITS.get(mid, set())
        if known_vat and vat_digits & known_vat:
            score += 12
            strong = True
            reasons.append("vat_id_match")

        plz = str(mandant.postal_code or "").strip()
        if plz and _norm(plz) in blob_norm:
            score += 3
            reasons.append("postal_code_in_text")

        city = str(mandant.city or "").strip()
        if city and (_norm(city) in blob_norm or _fuzzy_in_blob(city, blob_norm, threshold=0.88)):
            score += 2
            reasons.append("city_in_text")

        street = str(mandant.street or "").strip()
        haus = str(mandant.house_number or "").strip()
        street_line = f"{street} {haus}".strip()
        if street and (_norm(street) in blob_norm or _fuzzy_in_blob(street, blob_norm, threshold=0.72)):
            score += 4
            strong = True
            reasons.append("street_fuzzy_match")
        elif street_line and _fuzzy_in_blob(street_line, blob_norm, threshold=0.68):
            score += 4
            strong = True
            reasons.append("street_line_fuzzy_match")

        company_norm = _norm(mandant.company_name)
        if company_norm and company_norm in blob_norm:
            score += 5
            strong = True
            reasons.append("company_exact_in_text")
        else:
            sig = _company_signature(mandant.company_name)
            fuzzy_hits = sum(1 for token in sig if len(token) >= 5 and _fuzzy_in_blob(token, blob_norm, threshold=0.74))
            if "askb" in blob_norm and fuzzy_hits >= 1:
                score += 3
                reasons.append("company_token_fuzzy")
            elif fuzzy_hits >= 2:
                score += 3
                reasons.append("company_tokens_fuzzy")

        for contact in contacts_by_mandant.get(mid, []):
            full = _norm(f"{contact.first_name or ''}{contact.last_name or ''}")
            if full and full in blob_norm:
                score += 2
                strong = True
                reasons.append("contact_name_in_text")
                break

        if (
            plz
            and _norm(plz) in blob_norm
            and city
            and _norm(city) in blob_norm
            and street
            and (_fuzzy_in_blob(street, blob_norm, threshold=0.72) or _norm(street) in blob_norm)
        ):
            strong = True
            reasons.append("address_triple_plz_city_street")

        if (strong and score >= 5) or score >= 7:
            candidates.append((mandant, score, reasons, strong))

    if not candidates:
        return None, {"score": 0, "reasons": ["no_mandant_fuzzy_match"], "validated": False, "source": "fuzzy"}

    candidates.sort(key=lambda row: (-row[1], -len(row[2]), str(row[0].company_name or "")))
    best, best_score, best_reasons, _ = candidates[0]
    meta: dict[str, Any] = {
        "score": best_score,
        "reasons": best_reasons,
        "validated": True,
        "source": "invoice_text_fuzzy_match",
    }
    if len(candidates) > 1 and candidates[1][1] == best_score:
        meta["ambiguous"] = True
        meta["runner_up"] = str(candidates[1][0].company_name or "")
    return best, meta


def resolve_mandant_recipient_fuzzy(
    db: Session,
    *,
    invoice_text: str,
) -> tuple[Mandant | None, dict[str, Any], dict[str, Any]]:
    mandant, meta = find_best_mandant_fuzzy(db, invoice_text=invoice_text)
    if mandant is None:
        return None, {}, meta
    return mandant, mandant_recipient_db_fields(mandant), meta
