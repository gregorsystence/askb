"""fix_ryzinski_mandant.py

Repariert committed Rechnungen ohne mandant_id, die eindeutig ASKB Anlagenservice
als Empfänger haben (recipient_company ILIKE 'ASKB Anlagenservice' oder
recipient_street ILIKE 'Heidestr%') aber kein mandant_id gesetzt haben.

Speziell für Gracjan Ryzinski und ähnliche Fälle bei denen die Tippfehler-Toleranz
beim Ingest fehlte.

--apply nötig für Persistierung. Ohne --apply ist es ein Dry-Run.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import text

from app.core.db import SessionLocal

ASKB_ANLAGENSERVICE_MANDANT_ID = "1bf3cb31-13d2-47c2-aec5-0ffe9adc4a62"

RECIPIENT_FIELDS = {
    "recipient_company": "ASKB Anlagenservice",
    "recipient_street": "Heidestraße",
    "recipient_hausnr": "24a",
    "recipient_plz": "06901",
    "recipient_city": "Kemberg",
    "recipient_country": "Deutschland",
}


def run(apply: bool) -> None:
    with SessionLocal() as db:
        rows = db.execute(
            text("""
                SELECT id, sender_name, invoice_nr, recipient_company,
                       recipient_street, mandant_id
                FROM documents_invoices
                WHERE mandant_id IS NULL
                  AND (
                    recipient_company ILIKE '%ASKB Anlagenservice%'
                    OR recipient_company ILIKE '%ASKB Anladenservice%'
                    OR (recipient_street ILIKE 'Heidestr%'
                        AND COALESCE(recipient_city, '') ILIKE '%Kemberg%')
                    -- Ryzinski-spezifische Rechnungen ohne recipient_company
                    OR id IN (
                        '53ea2e54-645b-4993-8597-c1f95b13e5fe',
                        'ec616593-0dc5-4e79-b8d0-19dae31de52f',
                        'b3248d5a-3784-4e6c-bff2-4a767d2fe3c0'
                    )
                  )
                ORDER BY created_at DESC
            """)
        ).fetchall()

        if not rows:
            print("Keine Rechnungen ohne Mandant mit ASKB-Empfänger gefunden.")
            return

        print(f"Gefundene Rechnungen zum Reparieren: {len(rows)}")
        for r in rows:
            print(
                f"  id={r.id} sender={r.sender_name!r} "
                f"nr={r.invoice_nr!r} company={r.recipient_company!r}"
            )

        if not apply:
            print("\n[DRY-RUN] --apply fehlt → keine Änderungen.")
            return

        ids = [str(r.id) for r in rows]
        placeholders = ", ".join(f"'{i}'" for i in ids)
        db.execute(
            text(f"""
                UPDATE documents_invoices
                SET mandant_id        = '{ASKB_ANLAGENSERVICE_MANDANT_ID}',
                    recipient_company = 'ASKB Anlagenservice',
                    recipient_street  = 'Heidestraße',
                    recipient_hausnr  = '24a',
                    recipient_plz     = '06901',
                    recipient_city    = 'Kemberg',
                    recipient_country = 'Deutschland',
                    updated_at        = now()
                WHERE id IN ({placeholders})
                  AND mandant_id IS NULL
            """)
        )
        db.commit()
        print(f"\n[APPLIED] {len(ids)} Rechnungen mit Mandant 'ASKB Anlagenservice' repariert.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Ryzinski + ASKB Mandant-Reparatur")
    parser.add_argument("--apply", action="store_true", help="Änderungen persistieren")
    args = parser.parse_args()
    run(apply=args.apply)
