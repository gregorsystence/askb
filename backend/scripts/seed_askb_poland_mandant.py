#!/usr/bin/env python3
"""Idempotent seed/upsert for the ASKB Poland mandant (ASKB Sp. z o.o.).

Looks up the row by a stable internal_code note or by company_name.
If found: ensures address fields are correct.
If missing: inserts a fresh row.

Usage:
    .venv/bin/python scripts/seed_askb_poland_mandant.py
"""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from sqlalchemy import text

from app.core.db import SessionLocal

# Seed data
_INTERNAL_NOTE = "seed_askb_poland_mandant"
_COMPANY_NAME = "ASKB Sp. z o.o."
_COMPANY_NAME_NORMALIZED = "askb_sp_zoo"
_STREET = "ul. Kolejowa"
_HOUSE_NUMBER = "38/1"
_POSTAL_CODE = "59-620"
_CITY = "Gryfów Śląski"
_COUNTRY = "Polen"

# NIP (Polish VAT number) — stored in mandant_fuzzy_match_lib.py and as notes
_NIP = "6161579379"


def _find_existing(db) -> str | None:
    """Return existing mandant UUID or None.

    Matches on normalized code, abbreviated name ('ASKB Sp. z o.o.'), full
    legal Polish name ('ASKB SPÓŁKA Z OGRANICZONĄ ODPOWIEDZIALNOŚCIĄ'), or
    the internal seed note.
    """
    row = db.execute(
        text(
            """
            SELECT id FROM mandants
            WHERE deleted_at IS NULL
              AND (
                company_name_normalized = :norm
                OR lower(company_name) = lower(:name)
                OR lower(company_name) LIKE lower(:legal_like)
                OR notes LIKE :note_like
              )
            ORDER BY updated_at DESC
            LIMIT 1
            """
        ),
        {
            "norm": _COMPANY_NAME_NORMALIZED,
            "name": _COMPANY_NAME,
            "legal_like": "%spółka z ograniczoną%",
            "note_like": f"%{_INTERNAL_NOTE}%",
        },
    ).fetchone()
    return str(row[0]) if row else None


def run() -> None:
    with SessionLocal() as db:
        existing_id = _find_existing(db)

        if existing_id:
            db.execute(
                text(
                    """
                    UPDATE mandants
                       SET company_name             = :name,
                           company_name_normalized  = :norm,
                           street                   = :street,
                           house_number             = :house,
                           postal_code              = :plz,
                           city                     = :city,
                           country                  = :country,
                           status                   = 'active',
                           notes                    = COALESCE(NULLIF(notes, ''), :note),
                           updated_at               = now()
                     WHERE id = :mid
                       AND deleted_at IS NULL
                    """
                ),
                {
                    "name": _COMPANY_NAME,
                    "norm": _COMPANY_NAME_NORMALIZED,
                    "street": _STREET,
                    "house": _HOUSE_NUMBER,
                    "plz": _POSTAL_CODE,
                    "city": _CITY,
                    "country": _COUNTRY,
                    "note": _INTERNAL_NOTE,
                    "mid": existing_id,
                },
            )
            db.commit()
            print(f"[seed_askb_poland] Updated existing mandant id={existing_id}")
        else:
            result = db.execute(
                text(
                    """
                    INSERT INTO mandants (
                        company_name, company_name_normalized,
                        street, house_number, postal_code, city, country,
                        status, notes
                    ) VALUES (
                        :name, :norm,
                        :street, :house, :plz, :city, :country,
                        'active', :note
                    )
                    RETURNING id
                    """
                ),
                {
                    "name": _COMPANY_NAME,
                    "norm": _COMPANY_NAME_NORMALIZED,
                    "street": _STREET,
                    "house": _HOUSE_NUMBER,
                    "plz": _POSTAL_CODE,
                    "city": _CITY,
                    "country": _COUNTRY,
                    "note": _INTERNAL_NOTE,
                },
            )
            new_id = result.fetchone()[0]
            db.commit()
            print(f"[seed_askb_poland] Inserted new mandant id={new_id}")
            existing_id = str(new_id)

        # Final verification
        row = db.execute(
            text(
                "SELECT id, company_name, postal_code, city, country FROM mandants "
                "WHERE id = :mid"
            ),
            {"mid": existing_id},
        ).fetchone()
        print(f"[seed_askb_poland] Verified: {dict(row._mapping)}")
        print(f"[seed_askb_poland] NIP {_NIP} is registered in mandant_fuzzy_match_lib.py")


if __name__ == "__main__":
    run()
