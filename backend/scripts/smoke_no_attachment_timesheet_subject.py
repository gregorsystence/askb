"""Smoke: no-attachment subject buzzwords route to email_stundenabrechnung (Maria case)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.services.matchers.email_bool import resolve_no_attachment_classification


def _session():
    url = open("/root/askb/backend/.env").read().split("DATABASE_URL=")[1].split("\n")[0].strip().strip('"')
    return sessionmaker(bind=create_engine(url))()


def test_stundennachweise_subject_routes_timesheet() -> None:
    db = _session()
    code, source = resolve_no_attachment_classification(
        db,
        subject="Fw: Stundennachweise KW 12,13,14",
        sender_email="maria.th.rath@gmail.com",
        sender_name="Maria-Theresia Rath",
        body_preview="Anbei die Stundennachweise",
    )
    assert code == "email_stundenabrechnung", (code, source)
    assert "buzzwords" in source, source
    db.close()


if __name__ == "__main__":
    test_stundennachweise_subject_routes_timesheet()
    print("smoke_no_attachment_timesheet_subject_ok")
