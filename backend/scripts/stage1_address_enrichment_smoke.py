"""Smoke: modular add_address_data enrichment is wired end-to-end.

  1) Form module registered + validate enforces required fields.
  2) build_submit_plan routes to the entity_address_upsert handler.
  3) The handler is registered in the orchestrator commit handlers.
  4) Address-gap detection helper returns a bool and never raises.

Run: PYTHONPATH=/root/askb/backend python backend/scripts/stage1_address_enrichment_smoke.py
"""

from __future__ import annotations

import sys

from app.core.db import SessionLocal
from app.forms.add_address_data import MODULE
from app.forms.master_data_batch import _entity_address_is_empty
from app.forms.orchestrator import _COMMIT_HANDLERS
from app.forms.registry import get_form_module
from app.forms.types import FormContext


def main() -> int:
    failures: list[str] = []
    db = SessionLocal()
    try:
        # 1) registered
        if get_form_module("add_address_data") is None:
            failures.append("add_address_data not registered")

        ctx = FormContext(scope="mail_stage")
        # validate: missing required -> invalid
        v = MODULE.validate({}, ctx)
        if v.valid or "street" not in v.errors or "city" not in v.errors:
            failures.append(f"validate did not enforce required fields: {v.errors}")
        # validate: complete -> valid
        ok = MODULE.validate(
            {"owner_kind": "kunde", "owner_id": "x", "street": "Hauptstr", "city": "Berlin"}, ctx
        )
        if not ok.valid:
            failures.append(f"valid payload wrongly rejected: {ok.errors}")

        # 2) build_submit_plan routes to entity_address_upsert
        plan = MODULE.build_submit_plan(
            {"owner_kind": "kunde", "owner_id": "x", "street": "Hauptstr", "city": "Berlin"}, ctx
        )
        handlers = [s.handler for s in plan.steps]
        if handlers != ["entity_address_upsert"]:
            failures.append(f"unexpected submit plan handlers: {handlers}")

        # 3) handler registered
        if "entity_address_upsert" not in _COMMIT_HANDLERS:
            failures.append("entity_address_upsert handler not registered")

        # 4) gap detection helper is safe
        for kind in ("kunde", "lieferant", "subunternehmer", "mandant", "unknown"):
            try:
                _entity_address_is_empty(db, owner_kind=kind, owner_id=None)
            except Exception as exc:  # pragma: no cover
                failures.append(f"_entity_address_is_empty raised for {kind}: {exc!r}")

        if failures:
            print("SMOKE FAIL:")
            for f in failures:
                print("  -", f)
            return 1
        print("SMOKE OK: add_address_data modular enrichment wired (form + handler + gap detection)")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
