"""Load contract field buzzwords from document_value_buzzwords."""
from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.document_value_buzzword import DocumentValueBuzzword

_DEFAULT_RAHMENVERTRAG_SU = (
    "rahmenvertrag für subunternehmer",
    "rahmenvertrag fur subunternehmer",
    "rahmenvertrag subunternehmer",
    "askb anlagenservice",
    "nachfolgend auftraggeber",
    "nachfolgend auftragnehmer",
    "rahmenvertrag zwischen",
)

_DEFAULT_CONTRACT_UNTIL = (
    "rahmenvertragslaufzeit",
    "laufzeit bis",
    "gültig bis",
    "gueltig bis",
)

_DEFAULT_SIGNATURE_ONLY = (
    "datum",
    "ort",
    "unterschrift",
    "unterzeichnet",
)

_DEFAULT_CONTRACT_HARD = (
    "werkvertrag",
    "rahmenvertrag",
    "geheimhaltungsvereinbarung",
    "vertrag zwischen",
    "allgemeine vertragsbedingungen",
    "vertragsbedingungen für nachunternehmer",
    "ehs-bestimmungen",
    "equipmentliste",
    "workpackage",
)

_DEFAULT_CONTRACT_PRAEAMBEL = (
    "nachfolgend auftraggeber",
    "nachfolgend auftragnehmer",
    "auftraggeber (ag)",
    "auftragnehmer (an)",
    "präambel",
    "im folgenden",
)

_DEFAULT_CONTRACT_EXCLUSION = (
    "rechnungsnummer",
    "rechnung nr",
    "lieferschein",
    "stundenzettel",
    "stundennachweis",
    "auftragsbestätigung",
)

_DEFAULT_SIGNATURE_MARKER = (
    "unterschrift",
    "gez.",
    "signiert",
    "unterzeichnet",
    "im auftrag",
)

# Per-subtype discriminator fallbacks (mirrors seed_contract_markers_buzzwords).
_DEFAULT_SUBTYPE_MARKERS: dict[str, tuple[str, ...]] = {
    "werkvertrag": ("werkvertrag",),
    "rahmenvertrag": ("rahmenvertrag", "rahmenvertrag für subunternehmer"),
    "nda": (
        "geheimhaltungsvereinbarung",
        "geheimhaltung",
        "verschwiegenheit",
        "vertrauliche informationen",
        "vertraulichkeitsvereinbarung",
        "non-disclosure",
    ),
    "contract_amendment": (
        "ergänzung zum werkvertrag",
        "ergaenzung zum werkvertrag",
        "ergänzung zum vertrag",
        "nachtrag",
        "ergänzung terminplan",
    ),
    "equipmentliste": ("equipmentliste", "equipment liste"),
    "ehs_terms": (
        "ehs-bestimmungen",
        "ehs bestimmungen",
        "environmental, health",
        "nachunternehmer-management",
    ),
    "agb_subcontractor": (
        "allgemeine vertragsbedingungen für nachunternehmer",
        "allgemeine vertragsbedingungen",
        "vertragsgrundlagen",
        "vob/b",
    ),
    "workpackage": ("workpackage", "work package", "projektinformation", "leistungsumfang"),
}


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


def rahmenvertrag_su_markers(db: Session | None) -> list[str]:
    return load_literal_buzzwords(db, "contract_rahmenvertrag_su", fallback=_DEFAULT_RAHMENVERTRAG_SU)


def contract_until_markers(db: Session | None) -> list[str]:
    return load_literal_buzzwords(db, "contract_until", fallback=_DEFAULT_CONTRACT_UNTIL)


def signature_only_markers(db: Session | None) -> list[str]:
    return load_literal_buzzwords(db, "contract_signature_only", fallback=_DEFAULT_SIGNATURE_ONLY)


def contract_hard_markers(db: Session | None) -> list[str]:
    return load_literal_buzzwords(db, "contract_hard", fallback=_DEFAULT_CONTRACT_HARD)


def contract_praeambel_markers(db: Session | None) -> list[str]:
    return load_literal_buzzwords(db, "contract_praeambel", fallback=_DEFAULT_CONTRACT_PRAEAMBEL)


def contract_exclusion_markers(db: Session | None) -> list[str]:
    return load_literal_buzzwords(db, "contract_exclusion", fallback=_DEFAULT_CONTRACT_EXCLUSION)


def contract_signature_markers(db: Session | None) -> list[str]:
    return load_literal_buzzwords(db, "contract_signature_marker", fallback=_DEFAULT_SIGNATURE_MARKER)


def contract_subtype_markers(db: Session | None, subtype: str) -> list[str]:
    fallback = _DEFAULT_SUBTYPE_MARKERS.get(subtype, ())
    return load_literal_buzzwords(db, f"contract_subtype_{subtype}", fallback=fallback)


def contract_subtype_codes() -> tuple[str, ...]:
    return tuple(_DEFAULT_SUBTYPE_MARKERS.keys())


__all__ = [
    "contract_exclusion_markers",
    "contract_hard_markers",
    "contract_praeambel_markers",
    "contract_signature_markers",
    "contract_subtype_codes",
    "contract_subtype_markers",
    "contract_until_markers",
    "load_literal_buzzwords",
    "load_regex_buzzwords",
    "rahmenvertrag_su_markers",
    "signature_only_markers",
]
