#!/usr/bin/env python3
"""Smoke: Postausgang / Sent folders are excluded from mail-stage sync scope."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.email_stage import _filter_blocked_folder_ids, _folder_path_blocked
from app.services.matchers.email_bool import normalize_token


def main() -> int:
    blocked = {"Postausgang", "Gesendete Elemente", "Sent Items", "Sent"}
    blocked_norm = {normalize_token(name) for name in blocked}

    assert _folder_path_blocked("Postausgang", blocked)
    assert _folder_path_blocked("Posteingang/Postausgang", blocked)
    assert _folder_path_blocked("Gesendete Elemente", blocked)
    assert _folder_path_blocked("Sent Items", blocked)
    assert not _folder_path_blocked("Posteingang", blocked)
    assert not _folder_path_blocked("polnische mitarbeiter", blocked)

    path_map = {
        "inbox-id": "Posteingang",
        "sent-id": "Postausgang",
        "nested-sent-id": "Posteingang/Gesendete Elemente",
    }
    filtered = _filter_blocked_folder_ids(
        ["inbox-id", "sent-id", "nested-sent-id"],
        path_map,
        blocked_names=blocked,
    )
    assert filtered == ["inbox-id"], filtered

    print("OK: postausgang/sent folders blocked from sync scope")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
