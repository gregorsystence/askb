"""CLI helper to create and run SharePoint import jobs."""
from __future__ import annotations

import argparse
import sys
from uuid import UUID

from sqlalchemy import select

from app.core.db import SessionLocal
from app.models.user import User
from app.services.document_import import advance_job, create_import_job, get_job_state


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run SharePoint document import.")
    parser.add_argument("--sharepoint-url", required=True, help="Shared folder URL")
    parser.add_argument(
        "--user-email",
        default="kai@askb.eu",
        help="User email used as started_by (default: kai@askb.eu)",
    )
    parser.add_argument(
        "--max-steps",
        type=int,
        default=500,
        help="Maximum number of advance steps",
    )
    args = parser.parse_args(argv)

    with SessionLocal() as db:
        user = db.execute(
            select(User).where(User.email == args.user_email.lower().strip())
        ).scalar_one_or_none()
        if not user:
            print(f"[import] user not found: {args.user_email}")
            return 1

        batch = create_import_job(db, user.id, args.sharepoint_url)
        print(f"[import] created job {batch.id}")

        for step in range(args.max_steps):
            _, state = advance_job(db, batch.id)
            print(
                f"[import] step={step+1} current_step={state.get('current_step')} "
                f"contractor_index={state.get('current_contractor_index')} "
                f"message={state.get('message')}"
            )
            if state.get("current_step") == "done":
                print("[import] finished")
                break
            if state.get("current_step") == "review":
                print("[import] stopped at review step (manual validation required)")
                break
        else:
            print("[import] max-steps reached")

        _, final_state = get_job_state(db, UUID(str(batch.id)))
        print(f"[import] final state: {final_state.get('current_step')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
