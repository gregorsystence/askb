"""Smoke for mandant recipient contact DB prefill + manual commit contract."""
from __future__ import annotations

import inspect

from app.services.email_stage import _validate_confirmable, batch_commit_stage_items
from app.services.matchers.invoice_bool import (
    _looks_person_name_line,
    _pick_mandant_contact,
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
            _ContactStub(first_name="Anna", last_name="Schmidt", position="Ansprechpartner"),
        ]
    )
    assert picked.last_name == "Schmidt", picked
    assert picked.first_name == "Anna", picked

    picked_single = _pick_mandant_contact([_ContactStub(first_name="Anna", last_name="Schmidt")])
    assert picked_single.last_name == "Schmidt", picked_single

    assert _looks_person_name_line("Schmidt") is True
    assert _looks_person_name_line("Beispiel GmbH") is False


def main() -> None:
    _assert_commit_contract()
    _assert_contact_picker()
    print("recipient_contact_prefill_smoke_ok")


if __name__ == "__main__":
    main()
