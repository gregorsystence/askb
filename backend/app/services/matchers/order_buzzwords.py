"""Load purchase order field buzzwords from document_value_buzzwords."""
from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.document_value_buzzword import DocumentValueBuzzword

_DEFAULT_ORDER_SU_SIGNALS = (
    "subunternehmer",
    "auftragnehmer",
    "dienstleister",
)

_DEFAULT_ORDER_SU_HEADER = (
    "bestellung",
    "lieferanschrift",
    "rechnungsanschrift",
    "leistungszeitraum",
)

_DEFAULT_ORDER_AUFTRAGNEHMER = (
    "auftragnehmer",
    "unterschrift auftragnehmer",
)

_DEFAULT_ORDER_MANDANT = (
    "askb anlagenservice",
    "steuernummer",
)

_DEFAULT_ORDER_HARD = (
    "bestellung",
    "bestellnummer",
    "bestell-nr",
    "purchase order",
)

_DEFAULT_ORDER_INCOMING = (
    "einkäufer",
    "einkaeufer",
    "ihre lieferantennummer",
    "unsere kundennummer",
    "incoterms",
    "einkaufsbedingungen",
    "lieferantenanschrift",
)

_DEFAULT_ORDER_OUTGOING = (
    "vertragsnummer",
    "leistungsbeschreibung",
    "nachunternehmer",
    "bestellbetrag",
    "regiestunden",
    "info@askb.eu",
    "askb anlagenservice",
)

_DEFAULT_ORDER_STRUCTURAL = (
    "lieferanschrift",
    "rechnungsanschrift",
    "liefertermin",
    "zahlungsbedingungen",
    "leistungszeitraum",
    "position",
)

_DEFAULT_ORDER_EXCLUSION = (
    "auftragsbestätigung",
    "auftragsbestaetigung",
    "lieferschein",
    "lieferscheinnummer",
)


def load_literal_buzzwords(db: Session | None, field_key: str, *, fallback: tuple[str, ...] = ()) -> list[str]:
    if db is None:
        return list(fallback)
    rows = db.execute(
        select(DocumentValueBuzzword.pattern).where(
            DocumentValueBuzzword.deleted_at.is_(None),
            DocumentValueBuzzword.is_active.is_(True),
            DocumentValueBuzzword.field_key == field_key,
            DocumentValueBuzzword.is_regex.is_(False),
        ).order_by(DocumentValueBuzzword.priority.desc())
    ).all()
    patterns = [str(row[0]).strip().lower() for row in rows if str(row[0] or "").strip()]
    return patterns or list(fallback)


def load_regex_buzzwords(db: Session | None, field_key: str) -> list[re.Pattern[str]]:
    if db is None:
        return []
    rows = db.execute(
        select(DocumentValueBuzzword.pattern).where(
            DocumentValueBuzzword.deleted_at.is_(None),
            DocumentValueBuzzword.is_active.is_(True),
            DocumentValueBuzzword.field_key == field_key,
            DocumentValueBuzzword.is_regex.is_(True),
        ).order_by(DocumentValueBuzzword.priority.desc())
    ).all()
    compiled: list[re.Pattern[str]] = []
    for row in rows:
        raw = str(row[0] or "").strip()
        if not raw:
            continue
        try:
            compiled.append(re.compile(raw, re.IGNORECASE))
        except re.error:
            continue
    return compiled


def order_su_signals(db: Session | None) -> list[str]:
    return load_literal_buzzwords(db, "order_su_signal", fallback=_DEFAULT_ORDER_SU_SIGNALS)


def order_su_header_markers(db: Session | None) -> list[str]:
    markers = load_literal_buzzwords(db, "order_su_header", fallback=_DEFAULT_ORDER_SU_HEADER)
    markers.extend(load_literal_buzzwords(db, "order_delivery_section", fallback=()))
    markers.extend(load_literal_buzzwords(db, "order_auftragnehmer", fallback=_DEFAULT_ORDER_AUFTRAGNEHMER))
    return list(dict.fromkeys(markers))


def order_mandant_markers(db: Session | None) -> list[str]:
    return load_literal_buzzwords(db, "order_mandant", fallback=_DEFAULT_ORDER_MANDANT)


def order_hard_markers(db: Session | None) -> list[str]:
    return load_literal_buzzwords(db, "order_hard", fallback=_DEFAULT_ORDER_HARD)


def order_incoming_markers(db: Session | None) -> list[str]:
    return load_literal_buzzwords(db, "order_incoming_marker", fallback=_DEFAULT_ORDER_INCOMING)


def order_outgoing_markers(db: Session | None) -> list[str]:
    return load_literal_buzzwords(db, "order_outgoing_marker", fallback=_DEFAULT_ORDER_OUTGOING)


def order_structural_markers(db: Session | None) -> list[str]:
    return load_literal_buzzwords(db, "order_structural", fallback=_DEFAULT_ORDER_STRUCTURAL)


def order_exclusion_markers(db: Session | None) -> list[str]:
    return load_literal_buzzwords(db, "order_exclusion", fallback=_DEFAULT_ORDER_EXCLUSION)


def order_project_number_patterns(db: Session | None) -> list:
    return load_regex_buzzwords(db, "order_project_number")


__all__ = [
    "load_literal_buzzwords",
    "load_regex_buzzwords",
    "order_exclusion_markers",
    "order_hard_markers",
    "order_incoming_markers",
    "order_mandant_markers",
    "order_outgoing_markers",
    "order_project_number_patterns",
    "order_structural_markers",
    "order_su_header_markers",
    "order_su_signals",
]
