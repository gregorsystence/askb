#!/usr/bin/env python3
"""Pilot evaluation: extract timesheet lines from exemplar spreadsheet files."""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.services.matchers.timesheet_bool import _extract_lines_from_spreadsheet_preview  # noqa: E402
from app.services.spreadsheet_preview import build_spreadsheet_preview  # noqa: E402


def _build_sample_xlsx(path: Path) -> None:
    try:
        from openpyxl import Workbook  # type: ignore
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError("openpyxl required for sample generation") from exc
    wb = Workbook()
    ws = wb.active
    ws.title = "Stundenzettel"
    ws.append(["Datum", "Baustelle", "Kommt", "Geht", "Pause", "Stunden", "Name"])
    ws.append(["15.01.2026", "Projekt Alpha", "07:00", "16:00", "0,75", "8,25", "Max Mustermann"])
    ws.append(["16.01.2026", "Projekt Alpha", "07:15", "15:45", "0,50", "8,00", "Max Mustermann"])
    wb.save(path)


def evaluate_file(path: Path) -> dict:
    preview = build_spreadsheet_preview(path)
    lines = _extract_lines_from_spreadsheet_preview(preview)
    return {
        "file": str(path),
        "preview_truncated": bool(preview.get("truncated")),
        "sheet_count": len(preview.get("sheets") or []),
        "line_count": len(lines),
        "lines": lines,
        "errors": [],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Pilot timesheet line extraction")
    parser.add_argument("files", nargs="*", help="xlsx/xls files to evaluate")
    parser.add_argument("--sample", action="store_true", help="Run built-in sample workbook")
    args = parser.parse_args()

    targets: list[Path] = [Path(p) for p in args.files]
    if args.sample or not targets:
        with tempfile.TemporaryDirectory() as tmp:
            sample = Path(tmp) / "pilot_sample.xlsx"
            _build_sample_xlsx(sample)
            result = evaluate_file(sample)
            print(json.dumps(result, indent=2, default=str))
            if result["line_count"] < 1:
                print("PILOT_FAILED: no lines extracted from sample", file=sys.stderr)
                return 1
            print("PILOT_SAMPLE_OK")
            if not args.files:
                return 0

    report: list[dict] = []
    exit_code = 0
    for path in targets:
        if not path.exists():
            report.append({"file": str(path), "errors": ["file_not_found"], "line_count": 0, "lines": []})
            exit_code = 1
            continue
        try:
            report.append(evaluate_file(path))
        except Exception as exc:  # noqa: BLE001
            report.append({"file": str(path), "errors": [str(exc)], "line_count": 0, "lines": []})
            exit_code = 1

    print(json.dumps(report, indent=2, default=str))
    if exit_code == 0:
        print("PILOT_EXTRACT_OK")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
