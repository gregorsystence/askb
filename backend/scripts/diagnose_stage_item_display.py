#!/usr/bin/env python3
"""Read-only: compare DB stage item vs expected display fields for known message IDs."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.mail_stage import MailStageItem
from app.services.email_stage_dto_adapter import build_email_dto


MESSAGE_SUFFIXES = (
    "AAAiSwRcAAA=",
    "AAE46t4vAAA=",
)


def _summarize_item(item: MailStageItem) -> dict:
    mr = dict(item.matching_reasons or {})
    email_dto = build_email_dto(item)
    return {
        "id": str(item.id),
        "message_id_suffix": str(item.message_id or "")[-16:],
        "subject": item.subject,
        "sender_email": item.sender_email,
        "source_folder_path": item.source_folder_path,
        "source_folder_name": item.source_folder_name,
        "classification_type": item.classification_type,
        "entity_kind": item.entity_kind,
        "prematch_entity_id": str(item.prematch_entity_id or ""),
        "prematch_label": item.prematch_label,
        "matching_status": item.matching_status,
        "prematch_reason": item.prematch_reason,
        "recipient_addresses": mr.get("recipient_addresses"),
        "counterparty_emails": mr.get("counterparty_emails"),
        "mail_direction": mr.get("mail_direction"),
        "email_first_recipients": (mr.get("email_first_cache") or {}).get("recipient_addresses"),
        "hydration_dto": {
            "source_folder_path": email_dto.source_folder_path,
            "source_folder_name": email_dto.source_folder_name,
            "direction": email_dto.direction,
            "classification_type": email_dto.classification_type,
            "prematch_label": email_dto.prematch_label,
        },
    }


def main() -> None:
    engine = create_engine(Settings().database_url)
    with Session(engine) as db:
        for suffix in MESSAGE_SUFFIXES:
            item = db.scalars(
                select(MailStageItem)
                .where(MailStageItem.message_id.like(f"%{suffix}"))
                .where(MailStageItem.deleted_at.is_(None))
                .order_by(MailStageItem.created_at.desc())
                .limit(1)
            ).first()
            print(f"=== {suffix} ===")
            if not item:
                print(json.dumps({"error": "not_found"}, ensure_ascii=False, indent=2))
                continue
            print(json.dumps(_summarize_item(item), ensure_ascii=False, indent=2))

        contractor_id = "4b5757c7-ed17-4ef3-ad01-577d7c39b593"
        count = db.execute(
            text(
                """
                SELECT count(*) FROM documents_suscheine d
                JOIN document_types dt ON dt.id = d.document_type_id
                WHERE d.deleted_at IS NULL AND d.owner_kind = 'contractor'
                  AND d.owner_id = :cid
                  AND dt.storage_data_table IN ('documents_suscheine', 'documents')
                """
            ),
            {"cid": contractor_id},
        ).scalar()
        print(f"=== /su contractor docs (Korpysa) count={count} ===")
    print("diagnose_stage_item_display_ok")


if __name__ == "__main__":
    main()
