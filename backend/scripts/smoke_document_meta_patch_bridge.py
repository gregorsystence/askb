#!/usr/bin/env python3
"""Smoke: document_meta_manual patch-bridge semantics.

Verifies that:
  1. Timesheet fields (period_start, total_hours, worker_entity_id, lines) are
     persisted (not stripped) when saved via upsert_document_metadata.
  2. A second save with empty/None values keeps existing values (leer=noop).
  3. Junk/unknown keys are filtered (registry blocks them).
  4. Schein fields (document_number, valid_until) still work correctly.
  5. List key (lines) is only overwritten when non-empty list arrives.

Run from backend/:
    .venv/bin/python -m scripts.smoke_document_meta_patch_bridge
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.email_stage import (
    _patch_document_meta,
    _allowed_manual_fields,
    MANUAL_META_FIELDS_BY_DOCTYPE,
)


def _check(label: str, condition: bool, msg: str) -> bool:
    if not condition:
        print(f"FAIL [{label}]: {msg}")
        return False
    print(f"ok   [{label}]: {msg}")
    return True


def main() -> int:
    ok = True

    # ── Registry checks ──────────────────────────────────────────────────────
    ok &= _check(
        "registry-timesheet-su",
        "period_start" in _allowed_manual_fields("subcontractor_timesheet"),
        "_allowed_manual_fields('subcontractor_timesheet') contains period_start",
    )
    ok &= _check(
        "registry-timesheet-cu",
        "worker_entity_id" in _allowed_manual_fields("customer_timesheet"),
        "_allowed_manual_fields('customer_timesheet') contains worker_entity_id",
    )
    ok &= _check(
        "registry-other",
        "title" in _allowed_manual_fields("other"),
        "_allowed_manual_fields('other') contains title",
    )
    ok &= _check(
        "registry-schein-fallback",
        _allowed_manual_fields("a1") == _allowed_manual_fields("trade_registration"),
        "_allowed_manual_fields falls back to generic for schein types",
    )
    ok &= _check(
        "registry-schein-has-document_number",
        "document_number" in _allowed_manual_fields("a1"),
        "schein fallback contains document_number",
    )

    # ── Test 1: timesheet fields persisted (not stripped) ────────────────────
    result = _patch_document_meta(
        existing=None,
        payload={
            "attachment_id": "ignored-not-in-registry",
            "period_start": "2026-04-07",
            "period_end": "2026-04-17",
            "total_hours": "80,00",
            "worker_entity_id": "aabbcc00-1234-5678-9012-abcdef012345",
            "document_subtype": "standard_a",
            "notes": "Testnotiz",
            "junk_key": "should be ignored",
        },
        doc_type_code="subcontractor_timesheet",
    )
    ok &= _check(
        "ts-period_start-persisted",
        result.get("period_start") == "2026-04-07",
        f"period_start persisted (got {result.get('period_start')!r})",
    )
    ok &= _check(
        "ts-total_hours-persisted",
        result.get("total_hours") == "80,00",
        f"total_hours persisted (got {result.get('total_hours')!r})",
    )
    ok &= _check(
        "ts-worker_entity_id-persisted",
        result.get("worker_entity_id") == "aabbcc00-1234-5678-9012-abcdef012345",
        f"worker_entity_id persisted (got {result.get('worker_entity_id')!r})",
    )
    ok &= _check(
        "ts-junk-filtered",
        "junk_key" not in result,
        "junk_key not in result (filtered by registry)",
    )
    ok &= _check(
        "ts-attachment_id-filtered",
        "attachment_id" not in result,
        "attachment_id not in result (not a registry key)",
    )

    # ── Test 2: leer=noop — second save with empty/None keeps existing ───────
    existing = {
        "period_start": "2026-04-07",
        "period_end": "2026-04-17",
        "total_hours": "80,00",
        "worker_entity_id": "aabbcc00-1234-5678-9012-abcdef012345",
        "notes": "Original",
    }
    result2 = _patch_document_meta(
        existing=existing,
        payload={
            "period_start": "",        # empty -> no-op
            "period_end": None,        # None -> no-op
            "total_hours": "",         # empty -> no-op
            "notes": "Aktualisiert",   # non-empty -> update
        },
        doc_type_code="subcontractor_timesheet",
    )
    ok &= _check(
        "leer-noop-period_start",
        result2.get("period_start") == "2026-04-07",
        f"period_start unchanged after empty save (got {result2.get('period_start')!r})",
    )
    ok &= _check(
        "leer-noop-period_end",
        result2.get("period_end") == "2026-04-17",
        f"period_end unchanged after None save (got {result2.get('period_end')!r})",
    )
    ok &= _check(
        "leer-noop-total_hours",
        result2.get("total_hours") == "80,00",
        f"total_hours unchanged after empty save (got {result2.get('total_hours')!r})",
    )
    ok &= _check(
        "leer-noop-notes-updated",
        result2.get("notes") == "Aktualisiert",
        f"notes updated with non-empty value (got {result2.get('notes')!r})",
    )
    ok &= _check(
        "leer-noop-worker_entity_id-preserved",
        result2.get("worker_entity_id") == "aabbcc00-1234-5678-9012-abcdef012345",
        f"worker_entity_id preserved (not in payload) (got {result2.get('worker_entity_id')!r})",
    )

    # ── Test 3: list key (lines) — only overwrite when non-empty ─────────────
    existing_with_lines = {
        "period_start": "2026-04-07",
        "lines": [{"datum": "2026-04-07", "stunden_arbeitszeit": "10"}],
    }
    # Empty list -> no-op
    result3a = _patch_document_meta(
        existing=existing_with_lines,
        payload={"lines": []},
        doc_type_code="subcontractor_timesheet",
    )
    ok &= _check(
        "lines-empty-noop",
        len(result3a.get("lines", [])) == 1,
        f"lines not overwritten by empty list (got len={len(result3a.get('lines', []))})",
    )
    # Non-empty list -> update
    new_lines = [
        {"datum": "2026-04-07", "stunden_arbeitszeit": "10"},
        {"datum": "2026-04-08", "stunden_arbeitszeit": "10"},
    ]
    result3b = _patch_document_meta(
        existing=existing_with_lines,
        payload={"lines": new_lines},
        doc_type_code="subcontractor_timesheet",
    )
    ok &= _check(
        "lines-nonempty-update",
        len(result3b.get("lines", [])) == 2,
        f"lines overwritten by non-empty list (got len={len(result3b.get('lines', []))})",
    )

    # ── Test 4: schein fields still work ─────────────────────────────────────
    result4 = _patch_document_meta(
        existing=None,
        payload={
            "document_number": "AB-2026-001",
            "valid_until": "2027-08-31",
            "notes": "Schein note",
            "timesheet_field": "ignored for schein type",
        },
        doc_type_code="a1",
    )
    ok &= _check(
        "schein-document_number",
        result4.get("document_number") == "AB-2026-001",
        f"document_number persisted for schein (got {result4.get('document_number')!r})",
    )
    ok &= _check(
        "schein-valid_until",
        result4.get("valid_until") == "2027-08-31",
        f"valid_until persisted for schein (got {result4.get('valid_until')!r})",
    )
    ok &= _check(
        "schein-timesheet_field-filtered",
        "timesheet_field" not in result4,
        "timesheet_field not in schein result (filtered by registry)",
    )

    # ── Test 5: 'other' doc type fields ──────────────────────────────────────
    result5 = _patch_document_meta(
        existing=None,
        payload={
            "title": "Projektdokumentation Q1",
            "summary": "Zusammenfassung des Projekts",
            "category_id": "cat-123",
            "keywords": ["Projekt", "Q1", "2026"],
            "notes": "Relevante Notiz",
            "worker_entity_id": "should-be-ignored-for-other",
        },
        doc_type_code="other",
    )
    ok &= _check(
        "other-title-persisted",
        result5.get("title") == "Projektdokumentation Q1",
        f"title persisted for other (got {result5.get('title')!r})",
    )
    ok &= _check(
        "other-keywords-persisted",
        result5.get("keywords") == ["Projekt", "Q1", "2026"],
        f"keywords persisted for other (got {result5.get('keywords')!r})",
    )
    ok &= _check(
        "other-worker_entity_id-filtered",
        "worker_entity_id" not in result5,
        "worker_entity_id not in 'other' result (not in 'other' registry)",
    )

    if ok:
        print("\nOK smoke_document_meta_patch_bridge — all assertions passed")
        return 0
    print("\nFAIL smoke_document_meta_patch_bridge — see above")
    return 1


if __name__ == "__main__":
    sys.exit(main())
