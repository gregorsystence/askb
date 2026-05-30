"""Step 7 master data gap scan."""
from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.banking_account import BankingAccount
from app.models.mail_stage import MailStageAttachment, MailStageItem


def _entity_address_is_empty(db: Session, *, owner_kind: str, owner_id: Any) -> bool:
    """True when the matched entity has no usable street/city (address enrichment gap)."""
    kind = str(owner_kind or "").strip().lower()
    if not owner_id:
        return False
    try:
        if kind == "subunternehmer":
            from app.models.contractor import Contractor

            row = db.get(Contractor, owner_id)
            prefix = "contractor_"
        elif kind == "lieferant":
            from app.models.supplier import Supplier

            row = db.get(Supplier, owner_id)
            prefix = ""
        elif kind == "kunde":
            from app.models.customer import Customer

            row = db.get(Customer, owner_id)
            prefix = ""
        elif kind == "mandant":
            from app.models.mandant import Mandant

            row = db.get(Mandant, owner_id)
            prefix = ""
        else:
            return False
    except Exception:
        return False
    if row is None:
        return False
    street = str(getattr(row, f"{prefix}street", None) or "").strip()
    city = str(getattr(row, f"{prefix}city", None) or "").strip()
    return not street and not city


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
        # Address gap: matched entity has no street/city -> offer the dedicated address form.
        if _entity_address_is_empty(db, owner_kind=owner_kind, owner_id=owner_id):
            enrichments.append(
                {
                    "form_code": "add_address_data",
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
