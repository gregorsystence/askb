"""Invoice party label extraction via document_value_buzzwords (single source of truth)."""
from __future__ import annotations

import re
import time
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.document_value_buzzword import DocumentValueBuzzword

PARTY_RECIPIENT_LABEL_DEFAULTS: tuple[str, ...] = (
    "Auftraggeber",
    "Rechnungsempfänger",
    "Rechnungsempfaenger",
    "Leistungsempfänger",
    "Leistungsempfaenger",
    "Erwerber",
    "Käufer",
    "Kaufer",
    "Käufer/-in",
    "Käufer/in",
    "Nabywca",
    "Odbiorca",
    "Zleceniodawca",
)

PARTY_SENDER_LABEL_DEFAULTS: tuple[str, ...] = (
    "Auftragnehmer",
    "Rechnungsteller",
    "Leistungserbringer",
    "Sprzedawca",
    "Wykonawca",
    "Wystawca",
)

PARTY_SECTION_STOP_DEFAULTS: tuple[str, ...] = (
    "Beschreibung",
    "Rechnungsbetrag",
    "Zahlungsform",
    "Zahlungsart",
    "Zahlungsbedingungen",
    "Überweisung",
    "Ueberweisung",
    "Gemäß",
    "Gemaess",
    "UStG",
    "§13b",
    "13b",
    "Steuerschuldnerschaft",
    "Reverse Charge",
    "IBAN",
    "SWIFT",
    "BIC",
    "Szczegoly",
    "Podsumowanie",
)

PARTY_LABEL_GARBAGE_DEFAULTS: tuple[str, ...] = (
    "käufer",
    "kaeufer",
    "kaufer",
    "käufer/-in",
    "käufer/in",
    "käufer -in",
    "käufer und zahler",
    "kupujacy i platnik",
    "nabywca",
    "odbiorca",
    "zleceniodawca",
    "wykonawca",
    "sprzedawca",
    "erwerber",
    "verkäufer",
    "verkaeufer",
    "empfänger",
    "empfaenger",
    "rechnungsempfänger",
    "rechnungsempfaenger",
    "leistungsempfänger",
    "leistungsempfaenger",
    "auftraggeber",
    "buyer",
    "bill to",
)

_BUZZWORD_CACHE_TTL_SECONDS = 60.0
_PARTY_BUZZWORD_CACHE: dict[str, Any] = {"loaded_at": 0.0}


def clean_invoice_text(text: str | None) -> str:
    blob = str(text or "")
    blob = blob.replace("**", "")
    blob = re.sub(r"\r\n?", "\n", blob)
    return blob.strip()


def _dedupe_labels(labels: list[str]) -> tuple[str, ...]:
    out: list[str] = []
    seen: set[str] = set()
    for label in labels:
        token = str(label or "").strip()
        if not token:
            continue
        key = token.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(token)
    return tuple(out)


def _load_party_label_list(
    db: Session | None,
    field_key: str,
    defaults: tuple[str, ...],
) -> tuple[str, ...]:
    labels: list[str] = list(defaults)
    if db is not None:
        try:
            rows = db.execute(
                select(DocumentValueBuzzword)
                .where(
                    DocumentValueBuzzword.deleted_at.is_(None),
                    DocumentValueBuzzword.field_key == field_key,
                    DocumentValueBuzzword.is_active.is_(True),
                )
                .order_by(DocumentValueBuzzword.priority.desc(), DocumentValueBuzzword.created_at.asc())
            ).scalars().all()
            for row in rows:
                pattern = str(row.pattern or "").strip()
                if not pattern or bool(row.is_regex):
                    continue
                labels.append(pattern)
        except Exception:
            pass
    return _dedupe_labels(labels)


def _load_party_buzzwords(db: Session | None = None) -> dict[str, tuple[str, ...]]:
    now = time.time()
    loaded_at = float(_PARTY_BUZZWORD_CACHE.get("loaded_at") or 0.0)
    if (now - loaded_at) <= _BUZZWORD_CACHE_TTL_SECONDS and _PARTY_BUZZWORD_CACHE.get("recipient_labels"):
        return {
            "recipient_labels": tuple(_PARTY_BUZZWORD_CACHE.get("recipient_labels") or PARTY_RECIPIENT_LABEL_DEFAULTS),
            "sender_labels": tuple(_PARTY_BUZZWORD_CACHE.get("sender_labels") or PARTY_SENDER_LABEL_DEFAULTS),
            "section_stops": tuple(_PARTY_BUZZWORD_CACHE.get("section_stops") or PARTY_SECTION_STOP_DEFAULTS),
            "label_garbage": tuple(_PARTY_BUZZWORD_CACHE.get("label_garbage") or PARTY_LABEL_GARBAGE_DEFAULTS),
        }

    recipient_labels = _load_party_label_list(db, "party_recipient_label", PARTY_RECIPIENT_LABEL_DEFAULTS)
    sender_labels = _load_party_label_list(db, "party_sender_label", PARTY_SENDER_LABEL_DEFAULTS)
    section_stops = _load_party_label_list(db, "party_section_stop", PARTY_SECTION_STOP_DEFAULTS)
    label_garbage = _load_party_label_list(db, "party_label_garbage", PARTY_LABEL_GARBAGE_DEFAULTS)

    _PARTY_BUZZWORD_CACHE["loaded_at"] = now
    _PARTY_BUZZWORD_CACHE["recipient_labels"] = recipient_labels
    _PARTY_BUZZWORD_CACHE["sender_labels"] = sender_labels
    _PARTY_BUZZWORD_CACHE["section_stops"] = section_stops
    _PARTY_BUZZWORD_CACHE["label_garbage"] = label_garbage
    return {
        "recipient_labels": recipient_labels,
        "sender_labels": sender_labels,
        "section_stops": section_stops,
        "label_garbage": label_garbage,
    }


def _label_to_regex_alt(label: str) -> str:
    low = label.lower()
    if low in {"käufer", "kaufer", "kaeufer"}:
        return r"Käufer(?:/-in|/in|-in)?|Kaufer(?:/-in|/in|-in)?"
    return re.escape(label)


def _build_opener_pattern(labels: tuple[str, ...]) -> str:
    alts = [_label_to_regex_alt(label) for label in labels if str(label or "").strip()]
    if not alts:
        return "(?!) "
    return "(?:" + "|".join(alts) + ")"


def _build_stop_pattern(
    *,
    recipient_labels: tuple[str, ...],
    sender_labels: tuple[str, ...],
    section_stops: tuple[str, ...],
) -> str:
    stop_tokens: list[str] = []
    seen: set[str] = set()
    for token in (*recipient_labels, *sender_labels, *section_stops):
        key = str(token or "").strip().lower()
        if not key or key in seen:
            continue
        seen.add(key)
        stop_tokens.append(str(token).strip())
    return "|".join(re.escape(token) for token in stop_tokens)


def looks_like_recipient_label_garbage(value: str | None, *, db: Session | None = None) -> bool:
    """OCR party section openers (Käufer/Erwerber/Nabywca) are not company names."""
    text = str(value or "").strip()
    if not text:
        return False
    low = re.sub(r"\s+", " ", text.lower()).strip(" -:;,.")
    if not low:
        return False
    if low.startswith("/") or low.startswith("("):
        return True
    buzzwords = _load_party_buzzwords(db)
    garbage_tokens = buzzwords["label_garbage"]
    if low in garbage_tokens:
        return True
    if re.fullmatch(r"[\s/(-]*(?:käufer|kaeufer|kaufer|erwerber|nabywca|odbiorca)[\s/-in]*", low):
        return True
    if len(low) <= 48 and any(token in low for token in garbage_tokens):
        return True
    if re.search(r"\b(käufer|kaeufer|kaufer|erwerber)\s*[-/]\s*in\b", low):
        return True
    if re.search(r"\b(käufer|kaeufer)\s+und\s+(zahler|zahlerin)\b", low):
        return True
    return False


def _looks_person_name_line(value: str | None) -> bool:
    text = str(value or "").strip()
    if not text:
        return False
    if any(ch.isdigit() for ch in text):
        return False
    parts = [p for p in re.split(r"\s+", text) if p]
    if len(parts) < 2 or len(parts) > 4:
        return False
    blocked = ("gmbh", "sp.", "spolka", "ug", "ag", "service", "anlagenservice", "firma", "steuer", "rechnung")
    low = text.lower()
    if any(token in low for token in blocked):
        return False
    return True


def _split_person_name(value: str | None) -> tuple[str | None, str | None]:
    from app.services.matchers.bool_createcontact import resolve_contact_name_fields

    first_name, last_name = resolve_contact_name_fields(sender_email=None, sender_name=value)
    return last_name, first_name


def _has_value(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, tuple, dict)):
        return bool(value)
    return True


def parse_company_and_address(block: str | None, *, db: Session | None = None) -> dict[str, str | None]:
    text = clean_invoice_text(block)
    if not text:
        return {
            "company": None,
            "street": None,
            "hausnr": None,
            "plz": None,
            "city": None,
        }
    lines = [ln.strip(" -\t") for ln in text.split("\n") if ln.strip()]
    while lines and looks_like_recipient_label_garbage(lines[0], db=db):
        lines.pop(0)
    company = lines[0] if lines else None
    if company and looks_like_recipient_label_garbage(company, db=db):
        company = None
    street = None
    hausnr = None
    plz = None
    city = None
    for ln in lines:
        plz_city_match = re.search(
            r"\b(\d{2}-\d{3}|\d{4,5})\s+([A-Za-zÄÖÜäöüß\-\s]{2,})",
            ln,
        )
        if plz_city_match and not plz:
            plz = plz_city_match.group(1).strip()
            city = plz_city_match.group(2).strip()
        street_match = re.search(
            r"(?:ul\.?\s*)?([A-Za-zÄÖÜäöüß\-\s]{3,})\s+(\d+[a-zA-Z]?)",
            ln,
            flags=re.I,
        )
        if street_match and not street:
            street = street_match.group(1).strip()
            hausnr = street_match.group(2).strip()
    return {
        "company": company,
        "street": street,
        "hausnr": hausnr,
        "plz": plz,
        "city": city,
    }


def extract_letterhead_party_fields(text: str | None, *, db: Session | None = None) -> dict[str, Any]:
    blob = clean_invoice_text(text)
    if not blob:
        return {}
    lines = [ln.strip() for ln in blob.split("\n")]
    if not lines:
        return {}

    recipient_block_lines: list[str] = []
    sender_block_lines: list[str] = []
    for idx, raw in enumerate(lines):
        low = str(raw or "").strip().lower()
        if not low:
            continue
        if re.fullmatch(r"(für|fuer|an)\s*:?", low):
            sender_candidate = [ln.strip() for ln in lines[max(0, idx - 8):idx] if ln.strip()]
            if sender_candidate:
                sender_block_lines = sender_candidate[-6:]
            for nxt in lines[idx + 1: idx + 9]:
                v = str(nxt or "").strip()
                if not v:
                    if recipient_block_lines:
                        break
                    continue
                low_v = v.lower()
                if re.search(r"(datum|rechnung|invoice|steuer|ust|mwst|pos|menge|einzelpreis|gesamtpreis)\b", low_v):
                    break
                recipient_block_lines.append(v)
            break

    if not recipient_block_lines:
        return {}
    recipient_block = "\n".join(recipient_block_lines)
    sender_block = "\n".join(sender_block_lines) if sender_block_lines else None
    recipient = parse_company_and_address(recipient_block, db=db)
    sender = parse_company_and_address(sender_block, db=db)
    recipient_name = None
    recipient_firstname = None
    if len(recipient_block_lines) > 1 and _looks_person_name_line(recipient_block_lines[1]):
        recipient_name, recipient_firstname = _split_person_name(recipient_block_lines[1])
    return {
        "sender_company": sender.get("company"),
        "sender_street": sender.get("street"),
        "sender_hausnr": sender.get("hausnr"),
        "sender_plz": sender.get("plz"),
        "sender_city": sender.get("city"),
        "recipient_name": recipient_name,
        "recipient_firstname": recipient_firstname,
        "recipient_company": recipient.get("company"),
        "recipient_street": recipient.get("street"),
        "recipient_hausnr": recipient.get("hausnr"),
        "recipient_plz": recipient.get("plz"),
        "recipient_city": recipient.get("city"),
    }


def extract_polish_dual_block_parties(text: str | None, *, db: Session | None = None) -> dict[str, Any]:
    """GOFIN-style Polish invoices: seller block above buyer block without Sprzedawca/Nabywca labels."""
    blob = clean_invoice_text(text)
    if not blob:
        return {}
    if "gofin" not in blob.lower() and not re.search(r"\b\d{2}-\d{3}\b", blob):
        return {}
    lines = [ln.strip() for ln in blob.split("\n") if str(ln or "").strip()]
    if len(lines) < 4:
        return {}
    skip_markers = ("druki gofin", "programmversion", "gofin")
    content_start = 0
    for idx, raw in enumerate(lines[:10]):
        low = raw.lower()
        if any(marker in low for marker in skip_markers):
            content_start = idx + 1
    content = lines[content_start:]
    blocks: list[list[str]] = []
    current: list[str] = []
    plz_line = re.compile(r"\b\d{2}-\d{3}\b")
    invoice_start = re.compile(r"^(fv/|fs/|fr\s|faktura|rechnung|invoice)\b", flags=re.I)
    bank_start = re.compile(r"^(nazwa banku|nr konta|swift|iban)\b", flags=re.I)
    for raw in content:
        if invoice_start.search(raw) or bank_start.search(raw):
            if current:
                blocks.append(current)
                current = []
            break
        if re.search(r"^\d{1,2}\.\d{1,2}\.\d{4}", raw):
            if current:
                blocks.append(current)
                current = []
            break
        if not current and re.search(r"\b(nip|tel\.|telefon|regon)\b", raw, flags=re.I):
            continue
        current.append(raw)
        if plz_line.search(raw):
            blocks.append(current)
            current = []
    if current and len(current) >= 2:
        blocks.append(current)
    blocks = [block for block in blocks if len(block) >= 2]
    if len(blocks) < 2:
        return {}
    sender = parse_company_and_address("\n".join(blocks[0][:8]), db=db)
    recipient = parse_company_and_address("\n".join(blocks[1][:8]), db=db)
    return {
        "sender_company": sender.get("company"),
        "sender_street": sender.get("street"),
        "sender_hausnr": sender.get("hausnr"),
        "sender_plz": sender.get("plz"),
        "sender_city": sender.get("city"),
        "recipient_company": recipient.get("company"),
        "recipient_street": recipient.get("street"),
        "recipient_hausnr": recipient.get("hausnr"),
        "recipient_plz": recipient.get("plz"),
        "recipient_city": recipient.get("city"),
    }


def extract_invoice_party_fields(text: str | None, *, db: Session | None = None) -> dict[str, Any]:
    blob = clean_invoice_text(text)
    if not blob:
        return {}
    buzzwords = _load_party_buzzwords(db)
    recipient_labels = buzzwords["recipient_labels"]
    sender_labels = buzzwords["sender_labels"]
    stop_pattern = _build_stop_pattern(
        recipient_labels=recipient_labels,
        sender_labels=sender_labels,
        section_stops=buzzwords["section_stops"],
    )
    recipient_opener = _build_opener_pattern(recipient_labels)
    sender_opener = _build_opener_pattern(sender_labels)
    recipient_match = re.search(
        rf"{recipient_opener}\s*:?\s*(.+?)(?=(?:{stop_pattern})\s*:|$)",
        blob,
        flags=re.I | re.S,
    )
    sender_match = re.search(
        rf"{sender_opener}\s*:?\s*(.+?)(?=(?:{stop_pattern})\s*:|$)",
        blob,
        flags=re.I | re.S,
    )
    recipient = parse_company_and_address(recipient_match.group(1) if recipient_match else None, db=db)
    sender = parse_company_and_address(sender_match.group(1) if sender_match else None, db=db)
    out = {
        "sender_company": sender.get("company"),
        "sender_street": sender.get("street"),
        "sender_hausnr": sender.get("hausnr"),
        "sender_plz": sender.get("plz"),
        "sender_city": sender.get("city"),
        "recipient_company": recipient.get("company"),
        "recipient_street": recipient.get("street"),
        "recipient_hausnr": recipient.get("hausnr"),
        "recipient_plz": recipient.get("plz"),
        "recipient_city": recipient.get("city"),
    }
    letterhead = extract_letterhead_party_fields(blob, db=db)
    if letterhead:
        for key in (
            "sender_company",
            "sender_street",
            "sender_hausnr",
            "sender_plz",
            "sender_city",
            "recipient_company",
            "recipient_street",
            "recipient_hausnr",
            "recipient_plz",
            "recipient_city",
            "recipient_name",
            "recipient_firstname",
        ):
            if not _has_value(out.get(key)) and _has_value(letterhead.get(key)):
                out[key] = letterhead.get(key)
    polish_dual = extract_polish_dual_block_parties(blob, db=db)
    if polish_dual:
        for key in (
            "sender_company",
            "sender_street",
            "sender_hausnr",
            "sender_plz",
            "sender_city",
            "recipient_company",
            "recipient_street",
            "recipient_hausnr",
            "recipient_plz",
            "recipient_city",
        ):
            if not _has_value(out.get(key)) and _has_value(polish_dual.get(key)):
                out[key] = polish_dual.get(key)
    return out
