#!/usr/bin/env python3
"""Verify the contract routing + commit path wiring (read-only, no DB writes).

  - route._CONTRACT_CODES + commit_route._CONTRACT_CODES cover all subtypes,
  - evaluate_for_doctype routes a contract subtype to contract_bool,
  - the commit gate blocks on missing identifier / subtype (no upsert),
  - the backend form registry resolves 'contract',
  - UUID integrity regex rejects junk and accepts valid UUIDs.

Run from backend/: .venv/bin/python scripts/verify_contract_commit_path.py
"""
from __future__ import annotations

import sys
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.forms.registry import get_form_module, schema_for_form
from app.services.matchers import commit_route, route
from app.services.matchers.commit_contract import _UUID_RE, _commit_gate
from app.services.matchers.commit_types import CommitTarget
from app.services.matchers.route import evaluate_for_doctype
from app.services.matchers.types import InputContext

_SUBTYPES = {
    "werkvertrag",
    "rahmenvertrag",
    "nda",
    "contract_amendment",
    "equipmentliste",
    "ehs_terms",
    "agb_subcontractor",
    "workpackage",
}


def main() -> int:
    failures: list[str] = []

    # 1. Routing tables cover every subtype + generic contract.
    for code in _SUBTYPES | {"contract"}:
        if code not in route._CONTRACT_CODES:
            failures.append(f"route._CONTRACT_CODES missing {code}")
        if code not in commit_route._CONTRACT_CODES:
            failures.append(f"commit_route._CONTRACT_CODES missing {code}")

    # 2. evaluate_for_doctype routes a subtype ctx to contract_bool (carries subtype field).
    dec = evaluate_for_doctype(
        InputContext(
            doc_type_code="werkvertrag",
            text_original="WERKVERTRAG zwischen Auftraggeber und Auftragnehmer Projekt-Nr. 677015703",
            text_german="WERKVERTRAG zwischen Auftraggeber und Auftragnehmer Projekt-Nr. 677015703",
        )
    )
    if dec.accepted_fields.get("contract_subtype") != "werkvertrag":
        failures.append(f"evaluate_for_doctype did not route to contract_bool: {dec.accepted_fields}")

    # 3. Commit gate blocks on missing identifier / subtype (returns before any upsert).
    target = CommitTarget(scope="committed", content_hash="abc123")
    blocked = _commit_gate({"contract_subtype": "nda"}, target)
    if blocked[0] is not False or "contract_or_project_number_required" not in blocked[1]:
        failures.append(f"commit gate should block missing identifier: {blocked}")
    blocked2 = _commit_gate({"contract_number": "11-2025"}, target)
    if blocked2[0] is not False or "contract_subtype_required" not in blocked2[1]:
        failures.append(f"commit gate should block missing subtype: {blocked2}")
    ok = _commit_gate({"contract_subtype": "rahmenvertrag", "contract_number": "11-2025"}, target)
    if ok[0] is not True:
        failures.append(f"commit gate should pass with subtype + number: {ok}")

    # 4. Backend form registry resolves the contract form.
    if get_form_module("contract") is None:
        failures.append("backend form registry has no 'contract' module")
    schema = schema_for_form("contract")
    if not schema or not schema.get("fields"):
        failures.append("contract form schema empty")

    # 5. UUID integrity: regex rejects junk, accepts a valid UUID.
    if _UUID_RE.match("not-a-uuid"):
        failures.append("UUID regex accepted junk")
    if not _UUID_RE.match(str(uuid4())):
        failures.append("UUID regex rejected a valid UUID")

    if failures:
        print("COMMIT PATH FAIL:")
        for f in failures:
            print(f"  - {f}")
        return 1

    print("verify_contract_commit_path_ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
