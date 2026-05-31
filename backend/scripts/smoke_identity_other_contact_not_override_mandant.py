"""Smoke: other_contact must not override a concrete mandant/finanzamt exact-email match.

Run:
  PYTHONPATH=/root/askb/backend python backend/scripts/smoke_identity_other_contact_not_override_mandant.py
"""
from __future__ import annotations

import sys

from app.services.matchers.email_bool import pick_p1_identity_candidate


def _candidate(kind: str, entity_id: str, **extra):
    row = {
        "kind": kind,
        "entity_id": entity_id,
        "label": extra.get("label") or f"{kind}:{entity_id}",
        "source": "exact_email",
        "score": extra.get("score", 1.0),
        "parent_entity_kind": extra.get("parent_entity_kind"),
        "parent_entity_id": extra.get("parent_entity_id"),
    }
    return row


def main() -> int:
    # FR-like edgecase: invoice sender email hits a mandant-side contact AND a generic other_contact.
    candidates = [
        _candidate(
            "mandantkontakt",
            "11111111-1111-1111-1111-111111111111",
            parent_entity_kind="mandant",
            parent_entity_id="aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
            label="Max Mustermann (ASKB)",
        ),
        _candidate(
            "other_contact",
            "22222222-2222-2222-2222-222222222222",
            label="Sonstiger Kontakt",
        ),
    ]
    best, has_conflict = pick_p1_identity_candidate(candidates)
    if has_conflict:
        print("FAIL: unexpected conflict (mandantkontakt + other_contact)")
        return 1
    if not best or str(best.get("kind")) != "mandantkontakt":
        print(f"FAIL: expected mandantkontakt winner, got {best}")
        return 1
    print("OK: mandantkontakt wins over other_contact auxiliary hit")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

