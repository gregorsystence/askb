#!/usr/bin/env python3
"""Live-DB proof for domain identity matching (IFT, Böttcher) — read-only reprocess."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from app.models.mail_stage import MailStageItem
from app.services.matchers.email_bool import apply_identity_first_resolution


def _db_url() -> str:
    return open("/root/askb/backend/.env").read().split("DATABASE_URL=")[1].split("\n")[0].strip().strip('"')


def _prove_email(db: Session, *, sender: str, subject_hint: str | None = None) -> None:
    stmt = select(MailStageItem).where(MailStageItem.sender_email.ilike(sender))
    if subject_hint:
        stmt = stmt.where(MailStageItem.subject.ilike(f"%{subject_hint}%"))
    item = db.scalars(stmt.order_by(MailStageItem.created_at.desc()).limit(1)).first()
    if not item:
        print(f"SKIP no stage item for {sender}")
        return
    apply_identity_first_resolution(
        db,
        item=item,
        sender_email=item.sender_email,
        sender_name=item.sender_name,
        subject=item.subject,
        body_preview=item.body_preview,
        signature_text=item.signature_text,
        attachment_names=[],
        recipient_hints=list((item.matching_reasons or {}).get("recipient_addresses") or []),
        mailbox=item.mailbox,
        direction=str((item.matching_reasons or {}).get("mail_direction") or ""),
        has_attachments=bool(item.has_attachments),
    )
    db.flush()
    print(
        f"OK {sender} -> kind={item.entity_kind} status={item.matching_status} "
        f"prematch={item.prematch_entity_id} reason={item.prematch_reason}"
    )


def _prove_domain_only(db: Session, *, sender: str) -> None:
    from app.services.matchers.identity_fallback import domain_identity_apply_pick, resolve_domain_identity_candidates

    dc = resolve_domain_identity_candidates(db, probe_emails=[sender])
    pick = domain_identity_apply_pick(dc)
    print(f"DOMAIN {sender} -> pick={pick.get('kind') if pick else None} entity={pick.get('entity_id') if pick else None} label={pick.get('label') if pick else None}")


def main() -> None:
    engine = create_engine(_db_url())
    with Session(engine) as db:
        with engine.connect() as c:
            sus = c.execute(text("SELECT count(*) FROM documents_suscheine")).scalar()
            other = c.execute(text("SELECT count(*) FROM documents_other")).scalar()
            docs = c.execute(text("SELECT to_regclass('public.documents')")).scalar()
            print(f"DB documents_suscheine={sus} documents_other={other} documents={docs}")
        _prove_domain_only(db, sender="re-inv-de@ift-gmbh.net")
        _prove_email(db, sender="re-inv-de@ift-gmbh.net")
        _prove_email(db, sender="info@bueromarkt-ag.de", subject_hint="Meinung")
        _prove_email(db, sender="rachunkowe.biuro.em@gmail.com", subject_hint="WIATR")
    print("smoke_domain_identity_proof_ok")


if __name__ == "__main__":
    main()
