"""Smoke for mandant recipient contact DB prefill + manual commit contract."""
from __future__ import annotations

import inspect

from app.core.db import SessionLocal
from app.services.email_stage import _validate_confirmable, batch_commit_stage_items
from app.services.matchers.invoice_bool import (
    _looks_person_name_line,
    _pick_mandant_contact,
    resolve_mandant_recipient_contact_prefill,
)


class _ContactStub:
    def __init__(self, *, first_name: str | None, last_name: str, position: str | None = None):
        self.first_name = first_name
        self.last_name = last_name
        self.position = position


def _assert_commit_contract() -> None:
    src = inspect.getsource(_validate_confirmable)
    assert "item_not_staged" in src
    forbidden = (
        "ocr_not_ready",
        "prematch_entity_missing",
        "classification_not_ready",
        "matching_score_below_threshold",
    )
    for code in forbidden:
        assert code not in src, f"_validate_confirmable must not raise {code}"

    batch_src = inspect.getsource(batch_commit_stage_items)
    for token in ("only_ready", "is_ready_for_stage_list", "matching_status"):
        assert token not in batch_src, f"batch_commit must not gate on {token}"


def _assert_contact_picker() -> None:
    picked = _pick_mandant_contact(
        [
            _ContactStub(first_name="Max", last_name="Muster", position="Buchhaltung"),
            _ContactStub(first_name="Kai", last_name="Bischoff", position="Ansprechpartner"),
        ]
    )
    assert picked.last_name == "Bischoff", picked
    assert picked.first_name == "Kai", picked

    picked_single = _pick_mandant_contact([_ContactStub(first_name="Anna", last_name="Schmidt")])
    assert picked_single.last_name == "Schmidt", picked_single

    assert _looks_person_name_line("Bischoff") is True
    assert _looks_person_name_line("ASKB Anlagenservice") is False


def _assert_db_prefill() -> None:
    db = SessionLocal()
    try:
        prefill = resolve_mandant_recipient_contact_prefill(
            db,
            mandant_id=None,
            recipient_company="ASKB Anlagenservice",
        )
        if prefill:
            assert prefill.get("recipient_name") == "Bischoff", prefill
            assert prefill.get("recipient_firstname") == "Kai", prefill
        else:
            print("skip_db_prefill:no_main_mandant_in_db")

        blocked = resolve_mandant_recipient_contact_prefill(
            db,
            mandant_id=None,
            recipient_company="Bischoff",
        )
        assert blocked == {}, blocked
    finally:
        db.close()


def main() -> None:
    _assert_commit_contract()
    _assert_contact_picker()
    _assert_db_prefill()
    print("recipient_contact_prefill_smoke_ok")


if __name__ == "__main__":
    main()
