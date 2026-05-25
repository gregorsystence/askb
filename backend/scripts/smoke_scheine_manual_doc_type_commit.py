#!/usr/bin/env python3
"""Smoke: manual welder_pass must not be overridden by a1 filename heuristics at commit."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.doc_type_registry import normalize_doc_type_code
from app.services.matchers.route import evaluate_for_doctype
from app.services.matchers.types import Decision, InputContext


def _effective_scheine_commit_code(
    *,
    doc_type_code: str,
    decision: Decision | None,
    manual_doc_type_lock: bool,
) -> str:
    """Mirror commit_route scheine branch (no DB)."""
    code = normalize_doc_type_code(doc_type_code)
    effective = code
    if (
        not manual_doc_type_lock
        and decision
        and decision.accepted_fields.get("cert_type")
    ):
        cert_norm = normalize_doc_type_code(str(decision.accepted_fields["cert_type"]))
        if cert_norm and cert_norm not in {"other_proof", "su_scheine", "subschein"}:
            effective = cert_norm
    return effective


def main() -> int:
    filename = "2026-04-24_a1_bescheinigung_ochocki.pdf"
    text = (
        "Świadectwo spawacza\n"
        "Data egzaminu: 23.04.2026\n"
        "Egzamin teoretyczny i praktyczny wg EN 13067\n"
    )

    unlocked = evaluate_for_doctype(
        InputContext(
            doc_type_code="a1_certificate",
            text_original=text,
            text_german=text,
            attachment_filename=filename,
        )
    )
    unlocked_effective = _effective_scheine_commit_code(
        doc_type_code="a1_certificate",
        decision=unlocked,
        manual_doc_type_lock=False,
    )
    assert unlocked_effective in {"a1", "a1_certificate"}, unlocked_effective

    locked = evaluate_for_doctype(
        InputContext(
            doc_type_code="welder_pass",
            text_original=text,
            text_german=text,
            attachment_filename=filename,
        )
    )
    assert locked.accepted_fields.get("cert_type") in {"welder_pass", "welder_certificate"}, locked.accepted_fields

    manual_effective = _effective_scheine_commit_code(
        doc_type_code="welder_pass",
        decision=locked,
        manual_doc_type_lock=True,
    )
    assert manual_effective == "welder_pass", f"manual lock must keep welder_pass, got {manual_effective!r}"

    without_lock = _effective_scheine_commit_code(
        doc_type_code="welder_pass",
        decision=locked,
        manual_doc_type_lock=False,
    )
    assert without_lock == "welder_pass", "locked evaluate must still yield welder_pass cert_type"

    print("smoke_scheine_manual_doc_type_commit: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
