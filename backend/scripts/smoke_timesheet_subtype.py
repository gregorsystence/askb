#!/usr/bin/env python3
"""Smoke: DB-driven timesheet subtype detection + OCR-text line extraction.

Uses corpus-derived OCR text fixtures (tisoware / ASKB StandardA / IFT StandardB)
and the invoice-attachment collision (xlsx "Anhang zur Rechnung").

Run: cd backend && ./.venv/bin/python scripts/smoke_timesheet_subtype.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.db import SessionLocal
from app.services.matchers import timesheet_subtype
from app.services.matchers.timesheet_lines_extract import (
    collect_worker_names,
    extract_lines_from_text,
)

ASKB_TEXT = """STUNDENNACHWEIS
ASKB ANLAGENSERVICE
Kai Bischoff | Heidestraße 24a | 06901 Kemberg
Exentec Germany GmbH Infineon - Dresden - Modul 4
Auftraggeber Ort der Leistungserbringung
Name, Vorname Datum Von Bis Netto Stunden Beschreibung
Bäumel, Thomas 01.04.2026 07.00 18.00 10,00 KW 14
Bäumel, Tom 01.04.2026 07.00 18.00 10,00 KW 14
Stunden gesamt: 20,00
Bestätigung der geleisteten Stunden
"""

TISO_TEXT = """Exentec Germany GmbH Am Dillhof 5 D-63863 Eschau-Hobbach
Monatsübersicht (1) Datum : 26.05.26
HORBACZ Personalnr.: 67769314 April 2026
Kostenstelle: 99902-S Sub Dresden
Personengrp.: 998-Subunternehmer
Tag Anmeldung Abmeldung Abw. Pause Zeit Kost. Projekt Soll Ist UStd
Copyright (c) 1998-2025 tisoware
01.Mi 07:00 18:00 1:00 10:00 00902 677015559300 Subcontractor hours Const 8:00 10:00 2:00
"""

IFT_TEXT = """Arbeitszeitnachweis
Rev. 04
International facility technologies
Name (Mitarbeiter) Ort der Baustelle / Projekt Vorgesetzter
Jahr 2026 Monat April Bundesland Sachsen
Datum, Unterschrift Mitarbeiter Datum, (Stempel), Unterschrift Vorgesetzter IFT GmbH
"""

XLSX_TEXT = """Anhang zur Rechnung 121-03-26
Bestellnummer: 677113004
Mitarbeiter Bestellung Stunden Stundensatz KW Summe
Thomas Bäumel 677107168 90,00 60 10/11 5400
Gesamtbetrag netto 84720
"""


def main() -> int:
    db = SessionLocal()
    failures: list[str] = []
    try:
        markers, exclusions = timesheet_subtype.load_markers(db)
        print(f"loaded markers={len(markers)} exclusions={len(exclusions)}")

        cases = [
            ("ASKB StandardA", ASKB_TEXT, "standard_a", False),
            ("Tisoware", TISO_TEXT, "tisoware", False),
            ("IFT StandardB", IFT_TEXT, "standard_b", False),
        ]
        for name, text, expected, collision in cases:
            res = timesheet_subtype.detect_subtype(text, db=db)
            ok = res.subtype == expected and res.is_invoice_attachment_collision == collision
            status = "OK" if ok else "FAIL"
            print(f"[{status}] {name}: subtype={res.subtype} conf={res.confidence:.2f} collision={res.is_invoice_attachment_collision} scores={res.scores}")
            if not ok:
                failures.append(name)

        # collision: xlsx in sent items
        res = timesheet_subtype.detect_subtype(
            XLSX_TEXT,
            mime_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            source_folder="Sent Items",
            db=db,
        )
        ok = res.is_invoice_attachment_collision is True
        print(f"[{'OK' if ok else 'FAIL'}] xlsx Anhang zur Rechnung: collision={res.is_invoice_attachment_collision} reasons={res.collision_reasons}")
        if not ok:
            failures.append("xlsx_collision")

        # line extraction (ASKB)
        askb_lines = extract_lines_from_text(ASKB_TEXT)
        print(f"ASKB lines extracted: {len(askb_lines)} -> {askb_lines}")
        if len(askb_lines) < 2:
            failures.append("askb_lines")
        workers = collect_worker_names(ASKB_TEXT)
        print(f"ASKB workers: {workers}")
        if "Bäumel, Thomas" not in workers:
            failures.append("askb_workers")

        # tisoware day-row line extraction
        tiso_lines = extract_lines_from_text(TISO_TEXT)
        print(f"Tisoware lines extracted: {len(tiso_lines)} -> {tiso_lines}")

        if failures:
            print(f"\nFAILURES: {failures}")
            return 1
        print("\nALL SMOKE CHECKS PASSED")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
