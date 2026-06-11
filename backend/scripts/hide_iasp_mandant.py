"""Hide IASP Sp. z o.o. mandant from the admin UI.

Soft-deletes the IASP mandant (sets deleted_at) so it no longer appears in the
mandant administration list.  IASP relevance detection stays text-driven via
`detect_iasp_related` — this mandant row is not needed for matching.

ASKB DE/PL mandants are untouched.

Usage:
    cd backend
    .venv/bin/python scripts/hide_iasp_mandant.py           # dry-run
    .venv/bin/python scripts/hide_iasp_mandant.py --apply   # soft-delete
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select
from app.core.db import SessionLocal
from app.models.mandant import Mandant

# The known IASP mandant UUID from the database.
IASP_MANDANT_ID = "15892c45-3e64-4cc5-8f02-fb459892eccb"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true", help="Apply the soft-delete (default: dry-run)")
    args = parser.parse_args()

    with SessionLocal() as db:
        row = db.execute(
            select(Mandant).where(Mandant.id == IASP_MANDANT_ID)
        ).scalar_one_or_none()

        if row is None:
            # Also try looking up by company name in case UUID differs.
            row = db.execute(
                select(Mandant).where(Mandant.company_name.ilike("%iasp%"))
            ).scalar_one_or_none()

        if row is None:
            print("IASP mandant not found — nothing to do.")
            return

        print(f"Found IASP mandant: id={row.id!r} name={row.company_name!r} deleted_at={row.deleted_at!r}")

        if row.deleted_at is not None and str(row.status or "") == "inactive":
            print("Already soft-deleted + inactive — no change needed.")
            return

        if not args.apply:
            needs = []
            if row.deleted_at is None:
                needs.append("set deleted_at")
            if str(row.status or "") != "inactive":
                needs.append(f"set status=inactive (current: {row.status!r})")
            print(f"[DRY-RUN] Would: {', '.join(needs)}")
            print("Re-run with --apply to execute.")
            return

        if row.deleted_at is None:
            row.deleted_at = datetime.now(timezone.utc)
        row.status = "inactive"
        db.commit()
        db.refresh(row)
        print(f"[APPLIED] Soft-deleted IASP mandant: deleted_at={row.deleted_at!r} status={row.status!r}")


if __name__ == "__main__":
    main()
