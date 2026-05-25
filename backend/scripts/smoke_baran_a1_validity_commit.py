"""Smoke: Baran A1 validity extraction + commit field merge."""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.models.mail_stage import MailStageAttachment, MailStageItem
from app.services.email_stage import _resolve_scheine_commit_user_fields
from app.services.matchers.route import evaluate_for_doctype
from app.services.matchers.types import InputContext

BARAN_OCR = """
Formularz A1 / Formular A1
2.2 Data rozpoczęcia 2026-05-09
2.3 Data zakończenia 2027-05-07
6.10 Data 2026-05-06
SUSZKI, 13A
"""


def test_evaluate_a1_validity_fields() -> None:
    decision = evaluate_for_doctype(
        InputContext(doc_type_code="a1", text_original=BARAN_OCR, text_german=BARAN_OCR),
        db=None,
    )
    assert decision.accepted_fields.get("valid_from") == "2026-05-09", decision.accepted_fields
    assert decision.accepted_fields.get("valid_until") == "2027-05-07", decision.accepted_fields
    assert decision.accepted_fields.get("issue_date") == "2026-05-06", decision.accepted_fields
    assert decision.accepted_fields.get("cert_type") == "a1_certificate", decision.accepted_fields


def test_commit_merge_includes_preview_fields() -> None:
    item = MailStageItem(sender_email="test@example.com", entity_kind="subunternehmer")
    att = MailStageAttachment(
        attachment_name="2026-05-24_a1_bescheinigung_baran.pdf",
        ocr_text=BARAN_OCR,
    )
    att.extracted_features = {
        "document_preview_cached": {
            "prefill": {
                "valid_from": "2026-05-09",
                "valid_until": "2027-05-07",
                "issue_date": "2026-05-06",
            }
        }
    }
    decision = SimpleNamespace(accepted_fields={})
    merged = _resolve_scheine_commit_user_fields(att, item=item, decision=decision)
    assert merged.get("valid_from") == "2026-05-09", merged
    assert merged.get("valid_until") == "2027-05-07", merged
    assert merged.get("issue_date") == "2026-05-06", merged


if __name__ == "__main__":
    test_evaluate_a1_validity_fields()
    test_commit_merge_includes_preview_fields()
    print("smoke_baran_a1_validity_commit_ok")
