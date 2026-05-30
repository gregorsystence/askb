"""Smoke: entity_emails participates in the P1 exact-email identity union.

Verifies the UNION SQL executes and that a real entity_emails row (use_for_matching) resolves
to its owning entity via lookup_identity_candidates_by_email. Falls back to a no-op pass when no
matchable entity_emails rows exist in this DB.

Run: PYTHONPATH=/root/askb/backend python backend/scripts/stage1_entity_emails_union_smoke.py
"""

from __future__ import annotations

import sys

from sqlalchemy import select

from app.core.db import SessionLocal
from app.models.entity_email import EntityEmail
from app.services.matchers.identity_email_lookup import (
    lookup_email_hits,
    lookup_identity_candidates_by_email,
)

_SUPPORTED = {"subunternehmer", "contractor", "lieferant", "supplier", "kunde", "customer", "finanzamt"}


def main() -> int:
    db = SessionLocal()
    failures: list[str] = []
    try:
        # SQL must execute without error (validates the new UNION branch).
        lookup_email_hits(db, "smoke-nonexistent@example.invalid")

        row = db.execute(
            select(EntityEmail)
            .where(EntityEmail.deleted_at.is_(None), EntityEmail.use_for_matching.is_(True))
        ).scalars().first()

        matchable = None
        for cand in db.execute(
            select(EntityEmail).where(
                EntityEmail.deleted_at.is_(None), EntityEmail.use_for_matching.is_(True)
            )
        ).scalars():
            if str(cand.owner_kind or "").strip().lower() in _SUPPORTED and str(cand.email or "").strip():
                matchable = cand
                break

        if matchable is None:
            print(
                "SMOKE OK (no-op): union SQL executes; no matchable entity_emails rows present"
                f" (sample row owner_kind={getattr(row, 'owner_kind', None)!r})"
            )
            return 0

        candidates = lookup_identity_candidates_by_email(db, matchable.email)
        hit = next((c for c in candidates if str(c.get("entity_id")) == str(matchable.owner_id)), None)
        if hit is None:
            failures.append(
                f"entity_emails row {matchable.email!r} (owner={matchable.owner_kind}/{matchable.owner_id}) "
                f"did not resolve; got {[ (c.get('kind'), c.get('entity_id')) for c in candidates ]}"
            )
        else:
            print(
                f"SMOKE OK: entity_emails {matchable.email!r} -> kind={hit.get('kind')} "
                f"entity_id={hit.get('entity_id')} source={hit.get('source_table')}"
            )

        if failures:
            print("SMOKE FAIL:")
            for f in failures:
                print("  -", f)
            return 1
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
