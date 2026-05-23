#!/usr/bin/env python3
"""Smoke: batch SU invoice forward detection + per-attachment party resolution."""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models.mail_stage import MailStageAttachment, MailStageItem
from app.services.email_stage import (
    _extract_invoice_party_fields,
    build_attachment_invoice_preview,
    resolve_invoice_direction_context,
)
from app.services.matchers.classification_arbitrator import arbitrate_doc_type_signals
from app.services.matchers.email_bool import detect_batch_invoice_forward, recompute_item_matching

IRSB_ATTACHMENT_NAMES = [
    "Bartosz_Nejman_RG-NR_2026-004.pdf",
    "Grzegorz_Gajewski_RG-NR_04-2026.pdf",
    "Jakub_Domanski_RG-NR_4-2026.pdf",
    "Jakub_Korpysa_RG-NR_2026-02-03.pdf",
    "Konrad_Szuniewicz_RG-NR_2026-02-04.pdf",
    "Krzysztof_Slobodzian_RG-NR_3-2026.pdf",
    "Krzysztof_Walczak_RG-NR_4-2026.pdf",
    "Maciej_Kula_RG-NR_4-2026.pdf",
    "Wojciech_Kowalski_RG-NR_5-2026.pdf",
]

GOFIN_SAMPLE = """
Druki GOFIN
Bartosz Nejman
ul. Przykładowa 12
41-500 Chorzów
NIP 1234567890
IASP Sp. z o.o.
ul. Fabryczna 1
41-500 Chorzów
FV/2026/004
01.02.2026
Razem do zapłaty 1 500,00 PLN
"""


def _session():
    url = open("/root/askb/backend/.env").read().split("DATABASE_URL=")[1].split("\n")[0].strip().strip('"')
    return sessionmaker(bind=create_engine(url))()


def test_detect_batch_forward() -> None:
    batch, reasons = detect_batch_invoice_forward(
        mail_direction="sent",
        sender_email="kai.bischoff@askb.eu",
        subject="Rechnungen KW 8 und 9",
        body_preview="anbei die Rechnungen KW 8 und 9 zur Zahlung",
        attachment_names=IRSB_ATTACHMENT_NAMES,
        identity_candidates=[
            {"kind": "subunternehmer", "entity_id": str(uuid4())},
            {"kind": "subunternehmer", "entity_id": str(uuid4())},
        ],
    )
    assert batch is True, reasons
    assert any("batch_forward" in reason for reason in reasons)


def test_rg_filename_beats_tax_certificate() -> None:
    code, reasons = arbitrate_doc_type_signals(
        document_text="FV/2026/004\nRazem do zapłaty 1 500,00 PLN\nWartość netto 1 200,00",
        attachment_names=["Jakub_Korpysa_RG-NR_2026-02-03.pdf"],
        mail_direction="sent",
        heuristic_code="tax_certificate",
    )
    assert code == "subcontractor_invoice", (code, reasons)


def test_batch_item_clears_mail_entity_lock() -> None:
    db = _session()
    item = MailStageItem(
        mailbox="kai.bischoff@askb.eu",
        message_id=f"smoke-batch-{uuid4()}",
        sender_email="kai.bischoff@askb.eu",
        sender_name="Kai Bischoff",
        subject="Rechnungen KW 8 und 9",
        body_preview="anbei Rechnungen KW 8 und 9",
        entity_kind="subunternehmer",
        prematch_entity_id=str(uuid4()),
        prematch_label="Bäumel Thomas",
        classification_type="subcontractor_invoice",
    )
    item.matching_reasons = {"mail_direction": "sent"}
    db.add(item)
    db.flush()
    for name in IRSB_ATTACHMENT_NAMES[:3]:
        db.add(
            MailStageAttachment(
                mail_stage_item_id=item.id,
                attachment_name=name,
                file_hash=hashlib.sha256(name.encode()).hexdigest(),
                storage_path=f"/tmp/{name}",
                extracted_classification="subcontractor_invoice",
                ocr_text=GOFIN_SAMPLE,
            )
        )
    db.commit()
    try:
        recompute_item_matching(db, item)
        db.commit()
        db.refresh(item)
        assert item.matching_status == "needs_review"
        assert item.entity_kind == "unknown"
        assert item.prematch_entity_id is None
        assert (item.matching_reasons or {}).get("batch_invoice_forward") is True
    finally:
        db.delete(item)
        db.commit()


def test_attachment_preview_incoming_not_mail_sender() -> None:
    db = _session()
    item = MailStageItem(
        mailbox="kai.bischoff@askb.eu",
        message_id=f"smoke-preview-{uuid4()}",
        sender_email="kai.bischoff@askb.eu",
        sender_name="Kai Bischoff",
        subject="Rechnungen KW 8 und 9",
        entity_kind=None,
        classification_type="subcontractor_invoice",
    )
    item.matching_reasons = {"mail_direction": "sent", "batch_invoice_forward": True}
    attachment = MailStageAttachment(
        mail_stage_item_id=item.id,
        attachment_name="Bartosz_Nejman_RG-NR_2026-004.pdf",
        file_hash="0" * 64,
        storage_path="/tmp/smoke.pdf",
        extracted_classification="subcontractor_invoice",
        ocr_text=GOFIN_SAMPLE,
    )
    item.attachments = [attachment]
    party_fields = _extract_invoice_party_fields(GOFIN_SAMPLE)
    direction = resolve_invoice_direction_context(
        item,
        attachment,
        party_fields=party_fields,
        doc_type_code="subcontractor_invoice",
    )
    assert direction["invoice_type"] == "incoming"
    preview = build_attachment_invoice_preview(item, attachment)
    prefill = preview.get("prefill") or {}
    assert "Bäumel" not in str(prefill.get("sender_company") or "")
    assert "Bäumel" not in str(prefill.get("sender_name") or "")
    db.close()


def main() -> int:
    test_detect_batch_forward()
    test_rg_filename_beats_tax_certificate()
    test_batch_item_clears_mail_entity_lock()
    test_attachment_preview_incoming_not_mail_sender()
    print("smoke_batch_invoice_forward_irsb: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
