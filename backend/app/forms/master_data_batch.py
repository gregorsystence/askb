"""Step 7 master data gap scan."""
from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.banking_account import BankingAccount
from app.models.mail_stage import MailStageAttachment, MailStageItem


def run_step7_for_stage_item(db: Session, *, item_id: UUID) -> dict[str, Any]:
    item = db.get(MailStageItem, item_id)
    if item is None:
        return {"status": "not_found", "prepared_enrichments": []}
    enrichments: list[dict[str, Any]] = []
    owner_kind = str(item.entity_kind or "").strip()
    owner_id = item.prematch_entity_id
    if owner_kind and owner_id:
        banks = db.execute(
            select(BankingAccount.id).where(
                BankingAccount.owner_kind == owner_kind,
                BankingAccount.owner_id == owner_id,
                BankingAccount.deleted_at.is_(None),
            ).limit(1)
        ).scalar_one_or_none()
        if banks is None:
            enrichments.append(
                {
                    "form_code": "add_account_data",
                    "status": "pending_review",
                    "prefill": {"owner_kind": owner_kind, "owner_id": str(owner_id)},
                }
            )
    attachments = db.execute(
        select(MailStageAttachment).where(
            MailStageAttachment.mail_stage_item_id == item.id,
            MailStageAttachment.deleted_at.is_(None),
        )
    ).scalars().all()
    for att in attachments:
        features = dict(att.extracted_features or {})
        if features.get("needs_contact_enrichment"):
            enrichments.append(
                {
                    "form_code": "add_contact_data",
                    "status": "pending_review",
                    "attachment_id": str(att.id),
                    "prefill": dict(features.get("contact_enrichment_prefill") or {}),
                }
            )
    return {"status": "ok", "item_id": str(item_id), "prepared_enrichments": enrichments}
