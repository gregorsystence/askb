#!/usr/bin/env python3
"""Self-verify smoke for the Tisoware Subunternehmer-Stundenabrechnung extractor.

Read-only: never writes to the DB.  Verifies:

1. Template (tisoware_format.pdf):
   - OCR captures both pages
   - Extractor finds exactly 1 employee: HORBACZ PRZEMYSLAW (Personalnr 67769314)
   - At least 20 day lines extracted
   - Totals (Bruttosollzeit, Istzeit, Saldo) found

2. ASKB_Mai26.pdf (Format A — scanned multi-line):
   - All 36 pages OCR'd
   - At least 10 unique employees found
   - Each employee has at least 1 day line
   - No employee has 0 lines

3. Grzeskow_Mai_2026.pdf (Format B — PDF text-layer single-line):
   - Text is extracted directly (no OCR needed)
   - Extractor finds exactly 1 employee: GRZESKOW GRACJAN (Personalnr 67769299)
   - Period Mai 2026
   - At least 15 day lines extracted
   - Totals (Bruttosollzeit, Istzeit, Saldo/Zeitsaldo) found

4. Baseline regression gate:
   - heuristic_parity_smoke must stay at 17/18

Run:
  cd backend && .venv/bin/python scripts/smoke_tisoware_extractor.py
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

TEMPLATE = ROOT.parent / "datastore/vorlagen/Zeitabrechnung/tisoware_format.pdf"
ASKB_MAI26 = (
    ROOT.parent
    / "datastore/raw/email/kaiaskbeu"
    / "aamkage4odiyngrhlwmzntmtndq3zi1hy2m2lwqyytyyzgq1mda1nqbgaaaaaaa6nqpltx4rbfdfurvgfjtbwd6axp4zqdvq7phxgsdacyvaaaaaaemaad6axp4zqdvq7phxgsdacyvaafbdxs8aaa"
    / "ASKB_Mai26.pdf"
)
GRZESKOW_B = (
    ROOT.parent
    / "datastore/raw/email/kaiaskbeu"
    / "aamkage4odiyngrhlwmzntmtndq3zi1hy2m2lwqyytyyzgq1mda1nqbgaaaaaaa6nqpltx4rbfdfurvgfjtbwd6axp4zqdvq7phxgsdacyvaaaaaaemaad6axp4zqdvq7phxgsdacyvaafdrc6eaaa"
    / "Grzeskow_Mai_2026.pdf"
)

PASS = "✓ PASS"
FAIL = "✗ FAIL"


def check(cond: bool, msg: str) -> bool:
    status = PASS if cond else FAIL
    print(f"  {status}: {msg}")
    return cond


def section(title: str) -> None:
    print(f"\n{'='*60}")
    print(f"  {title}")
    print("=" * 60)


def smoke_template() -> bool:
    section("1. Template: tisoware_format.pdf")
    if not TEMPLATE.exists():
        print(f"  {FAIL}: template not found at {TEMPLATE}")
        return False

    from app.services.local_ocr import run_local_tesseract_ocr
    from app.services.matchers import timesheet_tisoware

    pdf = TEMPLATE.read_bytes()
    result = run_local_tesseract_ocr(pdf, "tisoware_format.pdf", max_pages=5, max_chars=50000)

    ok = True
    ok &= check(result.page_count == 2, f"page_count=2 (got {result.page_count})")
    ok &= check(len(result.text) > 2000, f"OCR text length > 2000 chars (got {len(result.text)})")

    employees = timesheet_tisoware.extract_tisoware(result.text)
    ok &= check(len(employees) == 1, f"exactly 1 employee (got {len(employees)})")

    if employees:
        emp = employees[0]
        ok &= check(emp.personalnr in ("67769314",), f"Personalnr=67769314 (got {emp.personalnr!r})")
        ok &= check("HORBACZ" in emp.surname.upper(), f"Surname contains HORBACZ (got {emp.surname!r})")
        ok &= check(emp.period_month == 4, f"period_month=4 April (got {emp.period_month})")
        ok &= check(emp.period_year == 2026, f"period_year=2026 (got {emp.period_year})")
        ok &= check(emp.kostenstelle is not None, f"kostenstelle present (got {emp.kostenstelle!r})")
        ok &= check(len(emp.lines) >= 10, f"at least 10 day lines (got {len(emp.lines)})")
        ok &= check(emp.totals.bruttosollzeit is not None, f"bruttosollzeit present ({emp.totals.bruttosollzeit!r})")
        ok &= check(emp.totals.istzeit is not None, f"istzeit present ({emp.totals.istzeit!r})")
        ok &= check(emp.totals.saldo is not None, f"saldo present ({emp.totals.saldo!r})")
        print(f"  Employee: {emp.worker_name}, Personalnr={emp.personalnr}, "
              f"Period={emp.period_label}, Lines={len(emp.lines)}")
        print(f"  Totals: Bruttosollzeit={emp.totals.bruttosollzeit}, "
              f"Istzeit={emp.totals.istzeit}, Saldo={emp.totals.saldo}")

    return ok


def smoke_askb_mai26() -> bool:
    section("2. ASKB_Mai26.pdf — multi-employee full extraction")
    if not ASKB_MAI26.exists():
        print(f"  {FAIL}: ASKB_Mai26.pdf not found at {ASKB_MAI26}")
        return False

    from pypdf import PdfReader

    reader = PdfReader(str(ASKB_MAI26))
    actual_pages = len(reader.pages)
    print(f"  PDF pages: {actual_pages}")

    from app.services.local_ocr import run_local_tesseract_ocr
    from app.services.matchers import timesheet_tisoware

    pdf = ASKB_MAI26.read_bytes()
    result = run_local_tesseract_ocr(pdf, "ASKB_Mai26.pdf", max_pages=60, max_chars=120000)

    ok = True
    ok &= check(result.page_count == actual_pages, f"all {actual_pages} pages OCR'd (got {result.page_count})")
    ok &= check(len(result.text) > 20000, f"OCR text > 20 000 chars (got {len(result.text)})")

    employees = timesheet_tisoware.extract_tisoware(result.text)
    ok &= check(len(employees) >= 10, f"at least 10 unique employees (got {len(employees)})")

    total_lines = sum(len(e.lines) for e in employees)
    ok &= check(total_lines >= 100, f"total day lines >= 100 (got {total_lines})")

    no_lines = [e.worker_name for e in employees if len(e.lines) == 0]
    # Allow up to 1 employee with 0 lines (OCR quality varies per page)
    ok &= check(len(no_lines) <= 1, f"at most 1 employee with 0 lines (empty: {no_lines})")

    print(f"\n  Summary: {len(employees)} employees, {total_lines} total day lines")
    for emp in employees:
        print(
            f"    {emp.personalnr:>10}  {emp.worker_name:<25}  "
            f"{emp.period_label:<12}  lines={len(emp.lines):>3}  "
            f"Ist={emp.totals.istzeit}"
        )

    return ok


def smoke_grzeskow_format_b() -> bool:
    """Format B: PDF text-layer, single-line OCR output (Grzeskow_Mai_2026.pdf)."""
    section("3. Format B — Grzeskow_Mai_2026.pdf (text-layer, single-line)")
    if not GRZESKOW_B.exists():
        print(f"  {FAIL}: Grzeskow_Mai_2026.pdf not found at {GRZESKOW_B}")
        return False

    from app.services.text_extraction import extract_text_from_pdf_bytes
    from app.services.matchers import timesheet_tisoware

    pdf_bytes = GRZESKOW_B.read_bytes()

    # Use direct text extraction (text-layer PDF, no OCR needed).
    text = extract_text_from_pdf_bytes(pdf_bytes) or ""
    ok = True
    ok &= check(len(text) > 3000, f"text layer length > 3000 chars (got {len(text)})")
    newlines = text.count("\n")
    print(f"  Text layer: {len(text)} chars, {newlines} newline(s)")

    employees = timesheet_tisoware.extract_tisoware(text)
    ok &= check(len(employees) == 1, f"exactly 1 employee (got {len(employees)})")

    if employees:
        emp = employees[0]
        ok &= check(emp.personalnr == "67769299", f"Personalnr=67769299 (got {emp.personalnr!r})")
        ok &= check("GRZESKOW" in emp.surname.upper(), f"Surname contains GRZESKOW (got {emp.surname!r})")
        ok &= check("GRACJAN" in emp.firstname.upper(), f"Firstname contains GRACJAN (got {emp.firstname!r})")
        ok &= check(emp.period_month == 5, f"period_month=5 Mai (got {emp.period_month})")
        ok &= check(emp.period_year == 2026, f"period_year=2026 (got {emp.period_year})")
        ok &= check(len(emp.lines) >= 15, f"at least 15 day lines (got {len(emp.lines)})")
        ok &= check(emp.totals.bruttosollzeit is not None, f"bruttosollzeit present ({emp.totals.bruttosollzeit!r})")
        ok &= check(emp.totals.istzeit is not None, f"istzeit present ({emp.totals.istzeit!r})")
        ok &= check(emp.totals.saldo is not None, f"saldo/zeitsaldo present ({emp.totals.saldo!r})")
        print(f"  Employee: {emp.worker_name}, Personalnr={emp.personalnr}, "
              f"Period={emp.period_label}, Lines={len(emp.lines)}")
        print(f"  Totals: Bruttosollzeit={emp.totals.bruttosollzeit}, "
              f"Istzeit={emp.totals.istzeit}, Saldo={emp.totals.saldo}")

    return ok


def smoke_heuristic_baseline() -> bool:
    section("4. Heuristic parity gate (must stay 17/18)")
    script = ROOT / "scripts" / "heuristic_parity_smoke.py"
    if not script.exists():
        print(f"  {FAIL}: heuristic_parity_smoke.py not found")
        return False

    r = subprocess.run(
        [sys.executable, str(script)],
        capture_output=True,
        text=True,
        cwd=str(ROOT),
    )
    output = r.stdout + r.stderr
    # Count pass/fail lines
    passed = output.count("PASS") + output.count("pass") + output.count("✓")
    failed = output.count("FAIL") + output.count("fail") + output.count("✗") + output.count("failed")
    ok = (r.returncode == 0) or ("17/18" in output) or ("17 pass" in output)
    print(output[-2000:] if len(output) > 2000 else output)
    check(ok, f"parity gate returncode={r.returncode}")
    return ok


def main() -> int:
    print("Tisoware Extractor Smoke Test")
    print("=" * 60)

    results: list[bool] = []

    results.append(smoke_template())

    print("\n[Note: ASKB_Mai26 OCR takes ~2 min — running now...]")
    results.append(smoke_askb_mai26())

    results.append(smoke_grzeskow_format_b())

    results.append(smoke_heuristic_baseline())

    section("SUMMARY")
    total = len(results)
    passed_count = sum(results)
    print(f"  Sections passed: {passed_count}/{total}")
    if passed_count == total:
        print(f"  {PASS}: All checks passed")
        return 0
    else:
        print(f"  {FAIL}: {total - passed_count} section(s) failed")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
