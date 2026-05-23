#!/usr/bin/env python3
"""Smoke: attachment-scoped invoice direction (sent batch forward stays incoming)."""
from __future__ import annotations

import sys
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.models.mail_stage import MailStageAttachment, MailStageItem
from app.services.email_stage import _resolve_invoice_type, resolve_invoice_direction_context


def _item(*, batch_forward: bool = False, entity_kind: str | None = None) -> MailStageItem:
    item = MailStageItem(
        mailbox="kai.bischoff@askb.eu",
        message_id=str(uuid4()),
        sender_email="kai.bischoff@askb.eu",
        entity_kind=entity_kind,
        classification_type="subcontractor_invoice",
    )
    reasons = {"mail_direction": "sent"}
    if batch_forward:
        reasons["batch_invoice_forward"] = True
    item.matching_reasons = reasons
    return item


def _attachment(name: str = "Bartosz_Nejman_RG-NR_2026-004.pdf") -> MailStageAttachment:
    return MailStageAttachment(
        mail_stage_item_id=uuid4(),
        attachment_name=name,
        file_hash="0" * 64,
        storage_path="/tmp/smoke.pdf",
        extracted_classification="subcontractor_invoice",
    )


def test_batch_forward_incoming() -> None:
    item = _item(batch_forward=True)
    att = _attachment()
    ctx = resolve_invoice_direction_context(
        item,
        att,
        party_fields={"sender_company": "Bartosz Nejman", "recipient_company": "IASP"},
        doc_type_code="subcontractor_invoice",
    )
    assert ctx["invoice_type"] == "incoming"
    assert _resolve_invoice_type(
        item=item,
        sender_type="subunternehmer",
        attachment=att,
        party_fields={"sender_company": "Bartosz Nejman"},
        doc_type_code="subcontractor_invoice",
    ) == "incoming"


def test_sent_subcontractor_without_batch_still_incoming() -> None:
    item = _item(batch_forward=False)
    att = _attachment()
    ctx = resolve_invoice_direction_context(
        item,
        att,
        party_fields={},
        doc_type_code="subcontractor_invoice",
    )
    assert ctx["invoice_type"] == "incoming"


def test_sent_mandant_outgoing_fallback() -> None:
    item = _item(batch_forward=False, entity_kind="mandant")
    att = MailStageAttachment(
        mail_stage_item_id=uuid4(),
        attachment_name="RG-NR_116-03-26.pdf",
        file_hash="0" * 64,
        storage_path="/tmp/smoke.pdf",
        extracted_classification="ausgangsrechnung",
    )
    ctx = resolve_invoice_direction_context(
        item,
        att,
        party_fields={},
        doc_type_code="ausgangsrechnung",
    )
    assert ctx["invoice_type"] == "outgoing"


def main() -> int:
    test_batch_forward_incoming()
    test_sent_subcontractor_without_batch_still_incoming()
    test_sent_mandant_outgoing_fallback()
    print("smoke_invoice_direction_arbitrator: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
