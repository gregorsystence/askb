"""
Fix: Move 4 wrongly committed documents from documents_orders → documents_contracts.

Documents committed as purchase_order (mail 856403ea, Exentec batch) that are
actually contract-family documents:

  47b626d0  Equipmentliste.pdf             → equipmentliste
  2796bf1e  Bischoff_Kai_WV_...sig.pdf     → werkvertrag
  69012cd6  ASKB_Workpackage_...ref1.pdf   → workpackage
  b2d7e503  IFD_M4_EHS_Protokoll_2026.pdf  → ehs_terms

All four: sender_type=kunde, sender_reference_id=Exentec d60bb845...
Local files are copied from bestellungen/kunde/ → contracts/customers/.
Sharepoint status is reset to 'pending' for re-upload to the correct folder.
"""
from __future__ import annotations

import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID

# Make sure we can import app modules
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text

from app.core.db import SessionLocal
from app.models.document_contract import DocumentContract
from app.models.document_order import DocumentOrder
from app.services.document_storage_path_registry import resolve_storage_directory

EXENTEC_ID = UUID("d60bb845-2dc0-436b-b2ea-06154f33c5f1")

CORRECTIONS = [
    {
        "order_id": UUID("47b626d0-0744-4026-82f3-e8d69b397d2f"),
        "original_filename": "Equipmentliste.pdf",
        "contract_subtype": "equipmentliste",
        "sender_type": "kunde",
        "sender_reference_id": EXENTEC_ID,
    },
    {
        "order_id": UUID("2796bf1e-bedb-46d9-a1ea-2bf3e97f9253"),
        "original_filename": "Bischoff_Kai_WV_Infineon_WP_Drains_CKE_2026_ref1_sig.pdf",
        "contract_subtype": "werkvertrag",
        "sender_type": "kunde",
        "sender_reference_id": EXENTEC_ID,
    },
    {
        "order_id": UUID("69012cd6-d799-44ec-8e87-1ab930471d59"),
        "original_filename": "ASKB_Workpackage_Drains_CKE_ref1.pdf",
        "contract_subtype": "workpackage",
        "sender_type": "kunde",
        "sender_reference_id": EXENTEC_ID,
    },
    {
        "order_id": UUID("b2d7e503-a52b-4407-9912-14a20137d01f"),
        "original_filename": "IFD_M4_EHS_Protokoll_2026_KW23.pdf",
        "contract_subtype": "ehs_terms",
        "sender_type": "kunde",
        "sender_reference_id": EXENTEC_ID,
    },
]


def _copy_file_to_contracts(source_path: str | None, original_filename: str, db) -> str | None:
    """Copy the file from the orders bucket to the contracts/customers bucket."""
    if not source_path or not Path(source_path).exists():
        print(f"  WARNING: source file missing: {source_path}")
        return None
    try:
        target_dir = resolve_storage_directory(db, ort="contracts_customers", create=True)
    except Exception as exc:
        print(f"  WARNING: could not resolve contracts_customers dir: {exc}")
        return None
    # Build a sensible filename (date-prefix from source if present)
    src = Path(source_path)
    dest = target_dir / src.name
    # Avoid name collisions
    if dest.exists():
        stem = src.stem
        suffix = src.suffix
        dest = target_dir / f"{stem}_fixed{suffix}"
    shutil.copy2(str(src), str(dest))
    print(f"  Copied: {source_path} → {dest}")
    return str(dest)


def run(dry_run: bool = False) -> None:
    with SessionLocal() as db:
        for fix in CORRECTIONS:
            order_id = fix["order_id"]
            print(f"\n--- {fix['original_filename']} ---")

            order_row = db.get(DocumentOrder, order_id)
            if order_row is None:
                print(f"  SKIP: order {order_id} not found (already fixed?)")
                continue

            if order_row.deleted_at is not None:
                print(f"  SKIP: order {order_id} already soft-deleted")
                continue

            # Copy file to contracts path
            new_file_path = None
            if not dry_run:
                new_file_path = _copy_file_to_contracts(
                    order_row.file_path,
                    fix["original_filename"],
                    db,
                )

            # Prepare notes for the new contract row (reset sharepoint to pending)
            old_notes: dict = {}
            try:
                old_notes = json.loads(str(order_row.notes or "{}")) or {}
            except (json.JSONDecodeError, ValueError):
                pass
            new_notes = {
                k: v for k, v in old_notes.items()
                if k not in {"sharepoint_copy_status", "sharepoint_item_id", "sharepoint_web_url",
                              "sharepoint_copy_attempts", "sharepoint_copy_last_error",
                              "sharepoint_copy_next_retry_at"}
            }
            new_notes["sharepoint_copy_status"] = "pending"
            new_notes["fixed_from_orders"] = str(order_id)

            if dry_run:
                print(f"  [DRY RUN] Would insert into documents_contracts:")
                print(f"    subtype={fix['contract_subtype']} sender={fix['sender_type']}")
                print(f"    new_file_path={new_file_path or '<copy-not-run>'}")
                print(f"  [DRY RUN] Would delete documents_orders row {order_id}")
                continue

            # Insert into documents_contracts
            contract_row = DocumentContract(
                storage_data_table="documents_contracts",
                file_path=new_file_path or order_row.file_path,
                original_filename=order_row.original_filename,
                new_filename=order_row.new_filename,
                mime_type=order_row.mime_type,
                size_bytes=order_row.size_bytes,
                content_hash=order_row.content_hash,
                source_file_path=order_row.source_file_path,
                source_original_filename=order_row.source_original_filename,
                source_mime_type=order_row.source_mime_type,
                sender_type=fix["sender_type"],
                sender_reference_id=fix["sender_reference_id"],
                mandant_id=order_row.mandant_id,
                mailbox=order_row.mailbox,
                message_id_o365=order_row.message_id_o365,
                source_stage_item_id=order_row.source_stage_item_id,
                source_email_id=order_row.source_email_id,
                notes=json.dumps(new_notes, ensure_ascii=False),
                document_text_original=order_row.document_text_original,
                document_text_german=order_row.document_text_german,
                contract_subtype=fix["contract_subtype"],
                party_bucket="customers",
                project_number=order_row.project_number if hasattr(order_row, "project_number") else None,
            )
            db.add(contract_row)
            db.flush()
            print(f"  Inserted documents_contracts row: {contract_row.id}")

            # Soft-delete the order row
            order_row.deleted_at = datetime.now(timezone.utc)
            db.add(order_row)
            print(f"  Soft-deleted documents_orders row: {order_id}")

        if not dry_run:
            db.commit()
            print("\n✓ All corrections committed.")
        else:
            print("\n[DRY RUN] Nothing committed.")


if __name__ == "__main__":
    is_dry = "--dry-run" in sys.argv
    if is_dry:
        print("=== DRY RUN — no changes will be written ===\n")
    run(dry_run=is_dry)
