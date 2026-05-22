#!/usr/bin/env python3
"""Smoke: thread itemAttachment refs must not count as stage attachments."""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.services.email_stage import (  # noqa: E402
    _apply_graph_attachment_truth_on_item,
    _filter_processable_file_attachments,
    _graph_processable_file_attachment_count,
    _is_processable_file_attachment,
)
from types import SimpleNamespace


def _meta(name: str, *, inline: bool = False, odata_type: str = "#microsoft.graph.fileAttachment") -> SimpleNamespace:
    return SimpleNamespace(name=name, is_inline=inline, odata_type=odata_type)


def _check_processable_filter() -> None:
    meta = [
        _meta("image.jpg", inline=True),
        _meta("invoice.pdf"),
        _meta("RE: earlier mail", odata_type="#microsoft.graph.itemAttachment"),
        _meta("Verbesserung", odata_type="#microsoft.graph.itemAttachment"),
    ]
    assert _graph_processable_file_attachment_count(meta) == 1
    assert len(_filter_processable_file_attachments(meta)) == 1
    assert not _is_processable_file_attachment(meta[2])


def _check_apply_truth() -> None:
    from app.core.db import SessionLocal
    from app.models.mail_stage import MailStageItem
    from sqlalchemy import select

    db = SessionLocal()
    try:
        item = db.execute(
            select(MailStageItem)
            .where(
                MailStageItem.deleted_at.is_(None),
                MailStageItem.subject.ilike("RE: Rechnungen und Kontoauszuege%"),
            )
            .limit(1)
        ).scalar_one_or_none()
        if item is None:
            print("skip live item check: no matching stage row")
            return
        meta = [
            _meta("RE: Abrechnung Januar 2026", odata_type="#microsoft.graph.itemAttachment"),
            _meta("Verbesserung der Zusammenarbeit", odata_type="#microsoft.graph.itemAttachment"),
        ]
        _apply_graph_attachment_truth_on_item(
            db,
            item,
            graph_has_attachments=True,
            attachment_meta=meta,
        )
        assert int(item.attachment_count or 0) == 0
        assert item.has_attachments is False
        db.rollback()
        print("live item truth check ok")
    finally:
        db.close()


def main() -> None:
    _check_processable_filter()
    _check_apply_truth()
    print("smoke_mailstage_attachment_filter: ok")


if __name__ == "__main__":
    main()
