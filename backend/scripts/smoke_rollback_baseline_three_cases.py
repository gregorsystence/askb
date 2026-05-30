#!/usr/bin/env python3
"""Regression gate: 3 Message-ID fixtures for the A+C rollback baseline (b2b3eb3).

Locks in the verified 29.05 mail-classification behaviour so future C-slices
cannot silently regress it. Read-only (no writes, no commit).

Acceptance (HARD):
  - case1 (Szuniewicz, Subunternehmer-Rechnung) -> subcontractor_invoice
  - case2 (ATA/Wozniak, Steuerdienstleister sendet als Lieferant) -> supplier_invoice

Known baseline defect (SOFT / documented, NOT a hard fail here):
  - case3 (Peitzsch, Betreff "Rechnung" + Dokument mit Steuerschuldnerschaft/§13b)
    -> tax_certificate. "Wort schlaegt Family"-Defekt. Ziel Phase C3/C4:
    §13b als Invoice-Family-Soft-Signal, nicht als Hard-Veto -> supplier/subcontractor_invoice.

If a fixture mail is not present in mail_stage_items, that case is SKIPPED
(data-dependent fixture), never a false failure.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import select

from app.core.db import SessionLocal
from app.models.mail_stage import MailStageAttachment, MailStageItem
from app.services.matchers.email_bool import resolve_message_classification

CASES = [
    {
        "label": "case1_szuniewicz_subcontractor_invoice",
        "message_id": "AAMkAGE4ODIyNGRhLWMzNTMtNDQ3Zi1hY2M2LWQyYTYyZGQ1MDA1NQBGAAAAAAA6_Nqpltx4RbFdFuRVgfJTBwD6Axp4zQdvQ7pHXGsDaCYVAAAAAAEMAAD6Axp4zQdvQ7pHXGsDaCYVAAFaIxwzAAA=",
        "expect": "subcontractor_invoice",
        "hard": True,
        "expect_entity_kind": "subunternehmer",
    },
    {
        "label": "case2_ata_wozniak_supplier_invoice",
        "message_id": "AAMkAGE4ODIyNGRhLWMzNTMtNDQ3Zi1hY2M2LWQyYTYyZGQ1MDA1NQBGAAAAAAA6_Nqpltx4RbFdFuRVgfJTBwD6Axp4zQdvQ7pHXGsDaCYVAAAAAAEMAAD6Axp4zQdvQ7pHXGsDaCYVAAFaIxwyAAA=",
        "expect": "supplier_invoice",
        "hard": True,
        "expect_entity_kind": "lieferant",
    },
    {
        "label": "case3_peitzsch_reverse_charge_invoice",
        "message_id": "AAMkAGE4ODIyNGRhLWMzNTMtNDQ3Zi1hY2M2LWQyYTYyZGQ1MDA1NQBGAAAAAAA6_Nqpltx4RbFdFuRVgfJTBwD6Axp4zQdvQ7pHXGsDaCYVAAAAAAEMAAD6Axp4zQdvQ7pHXGsDaCYVAAFaIxwuAAA=",
        # Baseline b2b3eb3 currently returns tax_certificate (known §13b defect).
        "expect": "tax_certificate",
        "hard": False,
        "expect_entity_kind": "subunternehmer",
    },
]


def _document_text(atts: list[MailStageAttachment]) -> str:
    for a in atts:
        feats = a.extracted_features or {}
        text = feats.get("translation_text_de") or feats.get("invoice_text_german") or (a.ocr_text or "")
        if text:
            return text
    return ""


def main() -> int:
    db = SessionLocal()
    hard_failures: list[str] = []
    soft_notes: list[str] = []
    skipped: list[str] = []
    try:
        for case in CASES:
            item = db.execute(
                select(MailStageItem).where(MailStageItem.message_id == case["message_id"])
            ).scalar_one_or_none()
            if item is None:
                skipped.append(case["label"])
                print(f"SKIP {case['label']}: fixture mail not in mail_stage_items")
                continue
            atts = db.execute(
                select(MailStageAttachment).where(
                    MailStageAttachment.mail_stage_item_id == item.id,
                    MailStageAttachment.deleted_at.is_(None),
                )
            ).scalars().all()
            code, reason = resolve_message_classification(
                db,
                subject=item.subject,
                sender_email=item.sender_email,
                sender_name=item.sender_name,
                body_preview=getattr(item, "body_preview", None),
                attachment_names=[a.attachment_name for a in atts],
                locked_entity_kind=item.entity_kind,
                document_text=_document_text(atts)[:8000],
            )
            ok = code == case["expect"]
            tag = "OK  " if ok else ("FAIL" if case["hard"] else "WARN")
            print(f"{tag} {case['label']}: got={code} expect={case['expect']} | {reason}")
            if not ok:
                if case["hard"]:
                    hard_failures.append(f"{case['label']}: got={code} expect={case['expect']}")
                else:
                    soft_notes.append(f"{case['label']}: got={code} expect={case['expect']} (known defect)")

            # C1 invariant: entity-match-by-email lock must be present and not
            # silently dropped. The matched entity_kind + a prematch entity id are
            # the non-overridable reference (precedence above Score/LLM).
            ek = str(item.entity_kind or "")
            pid = str(item.prematch_entity_id or "").strip()
            entity_ok = ek == case["expect_entity_kind"] and bool(pid)
            etag = "OK  " if entity_ok else "FAIL"
            print(f"     {etag} entity-by-email: entity_kind={ek or '-'} prematch={'yes' if pid else 'no'} expect={case['expect_entity_kind']}")
            if not entity_ok:
                hard_failures.append(
                    f"{case['label']}: entity lock lost (entity_kind={ek or '-'} prematch={'yes' if pid else 'no'})"
                )
    finally:
        db.close()

    print()
    print(f"three-case baseline gate: hard_fail={len(hard_failures)} soft={len(soft_notes)} skipped={len(skipped)}")
    for f in hard_failures:
        print("  HARD:", f)
    for n in soft_notes:
        print("  note:", n)
    return 1 if hard_failures else 0


if __name__ == "__main__":
    sys.exit(main())
