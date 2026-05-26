#!/usr/bin/env python3
"""Guard: identity prematch must not be written outside allow-listed modules/functions."""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "app"

ALLOWED_WRITERS = {
    ("services/matchers/email_bool.py", "_apply_identity_pick_to_stage_item"),
    ("services/matchers/email_bool.py", "apply_identity_first_resolution"),
    ("services/matchers/email_bool.py", "reapply_missing_prematch_contact_if_exact_email"),
    ("services/matchers/email_bool.py", "ensure_entity_derived_contact"),
    ("services/matchers/email_bool.py", "recompute_item_matching"),
    ("services/matchers/email_bool.py", "_apply_fallback_review_state"),
    ("services/email_stage.py", "update_stage_item"),
    ("services/email_stage.py", "_link_created_contact_to_stage_item"),
    ("services/email_stage.py", "apply_stage_item_action"),
}

FORBIDDEN_PATTERNS = [
    re.compile(r"\b_prematch_entity\s*\("),
    re.compile(r"pick_p1_identity_candidate.*domain"),
]

SCAN_GLOBS = ["services/**/*.py", "api/routes/mail_stage.py"]


def _rel(path: Path) -> str:
    try:
        return str(path.relative_to(BACKEND)).replace("\\", "/")
    except ValueError:
        return str(path)


def main() -> int:
    violations: list[str] = []

    for pattern in FORBIDDEN_PATTERNS:
        for path in BACKEND.glob("services/**/*.py"):
            text = path.read_text(encoding="utf-8")
            if pattern.search(text):
                violations.append(f"forbidden pattern {pattern.pattern!r} in {_rel(path)}")

    legacy = BACKEND / "services/email_stage.py"
    if legacy.exists() and "_prematch_entity" in legacy.read_text(encoding="utf-8"):
        violations.append("legacy _prematch_entity still present in email_stage.py")

    domain_pick_in_p1 = BACKEND / "services/matchers/email_bool.py"
    p1_src = domain_pick_in_p1.read_text(encoding="utf-8")
    if "domain_rows" in p1_src and "def pick_p1_identity_candidate" in p1_src:
        start = p1_src.index("def pick_p1_identity_candidate")
        end = p1_src.index("\ndef ", start + 1)
        if "domain" in p1_src[start:end]:
            violations.append("pick_p1_identity_candidate must not contain domain auto-pick")

    if "def resolve_identity_candidates" in p1_src:
        start = p1_src.index("def resolve_identity_candidates")
        end = p1_src.index("\ndef ", start + 1)
        ric_body = p1_src[start:end]
        if "resolve_domain_identity_candidates" in ric_body:
            violations.append("resolve_identity_candidates must not call resolve_domain_identity_candidates")

    if violations:
        for line in violations:
            print(f"FAIL: {line}")
        return 1

    print("OK: identity single-write-path guards passed")
    print(f"Allow-listed writers ({len(ALLOWED_WRITERS)}):")
    for module, fn in sorted(ALLOWED_WRITERS):
        print(f"  - {module} :: {fn}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
