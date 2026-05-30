"""Smoke: prematch contact resolution is entity-agnostic and real-contact-only.

Decision (chat): the prematch contact is a real contact person (resolved via exact-email
or subject-name match against the entity's contact table) or empty — uniform for every
entity kind. No synthetic firm-as-contact (the previous kunde vs subunternehmer asymmetry).

Checks:
  1) ensure_entity_derived_contact never writes a synthetic contact (always False).
  2) _resolve_prematch_contact returns a contact only when a real contact_id is present,
     symmetric for kunde and subunternehmer (no entity-id-as-contact).
  3) On live data: no resolved prematch_contact_id equals its own prematch_entity_id
     (i.e. no firm-as-contact) for subunternehmer/kunde/lieferant items.

Run: PYTHONPATH=/root/askb/backend python backend/scripts/stage1_contact_symmetry_smoke.py
"""

from __future__ import annotations

import sys

from sqlalchemy import text

from app.core.db import SessionLocal
from app.models.mail_stage import MailStageItem
from app.services.matchers.email_bool import (
    _resolve_prematch_contact,
    build_mail_matching_preview,
    ensure_entity_derived_contact,
)
from app.services.mail_stage_matching_contract import compose_matching_reasons_for_api


def main() -> int:
    db = SessionLocal()
    failures: list[str] = []
    try:
        # 1) + 2) Pure-logic symmetry (no synthetic firm-as-contact).
        for kind in ("subunternehmer", "kunde", "lieferant", "mandant"):
            cid, _label, inherited = _resolve_prematch_contact(
                entity_kind=kind,
                prematch_entity_id="11111111-1111-1111-1111-111111111111",
                prematch_entity_label="Some Firm",
                reasons={},  # no real contact resolved yet
                db=db,
            )
            if cid is not None or inherited:
                failures.append(
                    f"_resolve_prematch_contact synthesized a contact for {kind}: id={cid} inherited={inherited}"
                )
            # With a real contact_id present, it must be returned uniformly.
            cid2, _l2, _inh2 = _resolve_prematch_contact(
                entity_kind=kind,
                prematch_entity_id="11111111-1111-1111-1111-111111111111",
                prematch_entity_label="Some Firm",
                reasons={"prematch_contact_id": "22222222-2222-2222-2222-222222222222", "prematch_contact_label": "Doe, Jane"},
                db=db,
            )
            if cid2 != "22222222-2222-2222-2222-222222222222":
                failures.append(f"_resolve_prematch_contact dropped a real contact for {kind}: {cid2}")

        # 3) Live data: no firm-as-contact survives in the rendered preview.
        rows = db.execute(
            text(
                """
                SELECT id FROM mail_stage_items
                WHERE deleted_at IS NULL
                  AND processing_state NOT IN ('committed', 'discarded')
                  AND entity_kind IN ('subunternehmer', 'kunde', 'lieferant', 'mandant')
                  AND prematch_entity_id IS NOT NULL
                LIMIT 600
                """
            )
        ).fetchall()
        checked = 0
        synthetic = 0
        for r in rows:
            it = db.get(MailStageItem, r._mapping["id"])
            if not it:
                continue
            checked += 1
            # ensure_entity_derived_contact must be a no-op now.
            if ensure_entity_derived_contact(db, it) is not False:
                failures.append(f"ensure_entity_derived_contact wrote a contact for item {it.id}")
            preview = build_mail_matching_preview(db, item=it)
            eid = str(getattr(it, "prematch_entity_id", "") or "").strip()
            cid = str(preview.get("prematch_contact_id") or "").strip()
            composed = compose_matching_reasons_for_api(db, item=it, mail_preview=preview, attachments=[])
            ccid = str(composed.get("prematch_contact_id") or "").strip()
            cent = str((composed.get("entscheidung") or {}).get("prematch_contact_id") or "").strip()
            if eid and ((cid and cid == eid) or (ccid and ccid == eid) or (cent and cent == eid)):
                synthetic += 1
                if synthetic <= 5:
                    failures.append(f"firm-as-contact survives for item {it.id} (entity {eid})")

        print(f"live items checked={checked} firm_as_contact={synthetic}")
        if failures:
            print("SMOKE FAIL:")
            for f in failures[:20]:
                print("  -", f)
            return 1
        print("SMOKE OK: contact resolution entity-agnostic + real-contact-only (no firm-as-contact)")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
