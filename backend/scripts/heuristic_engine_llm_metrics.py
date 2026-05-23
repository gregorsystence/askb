#!/usr/bin/env python3
"""Measure HeuristicEngine LLM invocation budget on golden matrix cases.

Run: cd backend && ./.venv/bin/python scripts/heuristic_engine_llm_metrics.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.matchers.heuristic_engine import HeuristicEngine, llm_invocation_stats, reset_llm_invocation_stats

# Import golden cases from sibling script
from heuristic_engine_golden_matrix import GOLDEN_CASES  # noqa: E402


def main() -> int:
    reset_llm_invocation_stats()
    engine = HeuristicEngine()
    high_conf = 0
    for case in GOLDEN_CASES:
        decision, _type_detect = engine.run_attachment_classification(
            db=None,
            subject=None,
            sender=None,
            body_hint=None,
            attachment_name=case.get("filename"),
            text_original=case.get("text"),
            text_german=case.get("text"),
            invoke_llm_classify=True,
        )
        if decision.confidence >= 0.75 and decision.doc_type_code not in {"other", "other_proof"}:
            high_conf += 1

    stats = llm_invocation_stats()
    total_cases = len(GOLDEN_CASES)
    doc_llm = int(stats.get("llm_doc_type") or 0)
    field_llm = int(stats.get("llm_field") or 0)
    print(f"cases: {total_cases}")
    print(f"high_confidence_heuristic: {high_conf}/{total_cases}")
    print(f"llm_doc_type_calls: {doc_llm}")
    print(f"llm_field_calls: {field_llm}")
    print(f"llm_doc_type_per_case: {doc_llm / max(total_cases, 1):.2f}")
    target_ok = doc_llm <= total_cases
    print(f"budget_ok (doc_llm <= cases): {target_ok}")
    return 0 if target_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
