"""Smoke: blocked-folder purge helpers."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.services.email_stage import _mail_folder_row_blocked, _folder_path_blocked


def test_blocked_folder_detection() -> None:
    blocked = {"Postausgang", "Gesendete Elemente", "Sent Items", "Sent"}
    assert _mail_folder_row_blocked(source_folder_path="Postausgang", blocked_names=blocked)
    assert _mail_folder_row_blocked(source_folder_path="Posteingang/Postausgang", blocked_names=blocked)
    assert _mail_folder_row_blocked(source_folder_path=None, source_folder_name="Sent Items", blocked_names=blocked)
    assert not _mail_folder_row_blocked(source_folder_path="Posteingang", blocked_names=blocked)
    assert _folder_path_blocked("Gesendete Elemente", blocked)


if __name__ == "__main__":
    test_blocked_folder_detection()
    print("smoke_mail_folder_purge: OK")
