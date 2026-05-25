#!/usr/bin/env python3
"""Smoke: Bestellung Subunternehmer extraction (DE01-400-010 exemplar)."""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.services.matchers.email_bool import purchase_order_entity_kind_from_item_text
from app.services.matchers.order_bool import evaluate
from app.services.matchers.types import InputContext

_FIXTURE = """
ASKB ANLAGENSERVICE
Kai Bischoff
Heidestraße 24a
06901 Kemberg
Steuernummer: 115/207/00937
Szymon Walczak
c/o Pulit-Büroservice
Müllerstr. 156 A, Aufgang 8
13353 Berlin
Bestellung
Lieferanschrift Rechnungsanschrift
Kinetics Germany GmbH
c/o Infineon Technologies AG
Königsbrücker Straße 180
01099 Dresden
Germany
ASKB Anlagenservice
Kai Bischoff
Heidestraße 24a
06901 Kemberg
Germany
Beschreibung
Leistungsbeschreibung
Bestellnummer DE01-400-010
Datum 10.07.2025
Vertragsnummer 10-2025
Bestellbetrag / Netto 50.000,00 €
Leistungszeitraum 10.07.2025 - 31.03.2026
Auftragsbestätigungen sind an info@askb.eu zu übermitteln.
Unterschrift Auftragnehmer
"""


def main() -> None:
    engine = create_engine(Settings().database_url)
    with Session(engine) as db:
        ctx = InputContext(
            doc_type_code="purchase_order",
            text_original=_FIXTURE,
            text_german=_FIXTURE,
        )
        decision = evaluate(ctx, db=db)

        expected_fields = {
            "order_number": "DE01-400-010",
            "order_date": "2025-07-10",
            "contract_number": "10-2025",
            "service_period_start": "2025-07-10",
            "service_period_end": "2026-03-31",
        }
        for key, expected in expected_fields.items():
            actual = decision.accepted_fields.get(key)
            if str(actual) != expected:
                raise SystemExit(f"FAIL: {key} expected {expected!r}, got {actual!r}")

        if decision.accepted_fields.get("sender_type") != "subunternehmer":
            raise SystemExit(
                f"FAIL: sender_type expected subunternehmer, got {decision.accepted_fields.get('sender_type')!r}"
            )
        if not decision.accepted_fields.get("sender_reference_id"):
            raise SystemExit("FAIL: sender_reference_id missing (Szymon Walczak contractor match)")
        if not decision.accepted_fields.get("mandant_id"):
            raise SystemExit("FAIL: mandant_id missing (ASKB mandant match)")

        item = SimpleNamespace(
            subject="Bestellung DE01-400-010",
            body_text="",
            body_preview="",
        )
        kind = purchase_order_entity_kind_from_item_text(item, db, attachment_texts=[_FIXTURE])
        if kind != "subunternehmer":
            raise SystemExit(f"FAIL: entity_kind expected subunternehmer, got {kind!r}")

    print("smoke_order_subunternehmer_ok")


if __name__ == "__main__":
    main()
