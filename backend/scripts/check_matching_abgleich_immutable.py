#!/usr/bin/env python3
"""Guard: matching writers must not mutate abgleich outside the contract module."""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGETS = [
    ROOT / "app/services/matchers/email_bool.py",
    ROOT / "app/services/email_stage.py",
]

FORBIDDEN_PATTERNS = [
    re.compile(r'reasons\s*\[\s*["\']identity_candidates["\']\s*\]\s*='),
    re.compile(r'reasons\.pop\s*\(\s*["\']identity_candidates["\']'),
    re.compile(r'reasons\s*\[\s*["\']identity_match_basis["\']\s*\]\s*='),
    re.compile(r'item\.matching_reasons\s*=\s*_enrich_matching_reasons_for_display'),
]

ALLOWLIST_SNIPPETS = [
    "serialize_abgleich_candidates",
    "ensure_abgleich_snapshot",
    "compose_matching_reasons_for_api",
    "read_legacy_flat",
    "# guard:ok",
]


def main() -> int:
    violations: list[str] = []
    for path in TARGETS:
        text = path.read_text(encoding="utf-8")
        for line_no, line in enumerate(text.splitlines(), start=1):
            if any(snippet in line for snippet in ALLOWLIST_SNIPPETS):
                continue
            for pattern in FORBIDDEN_PATTERNS:
                if pattern.search(line):
                    violations.append(f"{path.relative_to(ROOT)}:{line_no}: {line.strip()}")
    if violations:
        print("FAIL: abgleich immutability guard violations:")
        for row in violations:
            print(f"  - {row}")
        return 1
    print("OK: abgleich immutability guard")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
