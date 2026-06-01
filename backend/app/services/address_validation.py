"""Address plausibility helpers — shared between live upsert and offline repair scripts."""
from __future__ import annotations

import re
from typing import Any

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
_HOUSE_NUMBER = re.compile(r"^[0-9A-Za-z][0-9A-Za-z/\-]{0,9}$")

_KNOWN_COUNTRIES = {
    "deutschland",
    "germany",
    "polen",
    "polska",
    "poland",
    "österreich",
    "osterreich",
    "schweiz",
    "niemcy",
}


def _t(value: Any) -> str:
    return str(value or "").strip()


def is_plausible_postal_code(value: str | None) -> bool:
    raw = _t(value).replace(" ", "")
    if not raw or _YEAR_LIKE.match(raw):
        return False
    return bool(_POSTAL_DE.match(raw) or _POSTAL_PL.match(raw))


def is_plausible_street(value: str | None) -> bool:
    raw = _t(value)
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


def is_plausible_city(value: str | None) -> bool:
    raw = _t(value).split("\n", 1)[0].strip()
    if len(raw) < 2 or len(raw) > 80:
        return False
    low = raw.lower()
    if low in _GARBAGE_CITY_TOKENS or any(token in low for token in _GARBAGE_CITY_TOKENS):
        return False
    if _YEAR_LIKE.match(raw):
        return False
    return True


def is_plausible_house_number(value: str | None) -> bool:
    raw = _t(value)
    if not raw:
        return False
    if len(raw) > 10 or re.fullmatch(r"\d{6,}", raw):
        return False
    return bool(_HOUSE_NUMBER.match(raw))


def is_plausible_country(value: str | None) -> bool:
    raw = _t(value)
    if not raw or len(raw) > 64 or "\n" in raw:
        return False
    low = raw.lower()
    return low in _KNOWN_COUNTRIES or len(raw.split()) <= 3


__all__ = [
    "is_plausible_city",
    "is_plausible_country",
    "is_plausible_house_number",
    "is_plausible_postal_code",
    "is_plausible_street",
]
