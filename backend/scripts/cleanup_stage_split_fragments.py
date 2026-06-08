"""cleanup_stage_split_fragments.py

Markiert legacy Split-PDF-Fragmente (_pNN-Anhänge) im Stage als 'exclude_from_commit'.

Die alten Auto-Split-Pipeline erzeugte Anhänge wie:
  Bischoff_Kai_WV_Infineon_WP_Drains_CKE_2026_p02.pdf
  Bischoff_Kai_WV_Infineon_WP_Drains_CKE_2026_p13.pdf

Diese sollen NICHT committed werden, wenn ein Originaldokument
(ohne _pNN-Suffix) im selben Stage-Item vorhanden ist.

Logik:
  - Wenn ein Parent-Original vorhanden ist: alle _pNN (N>=1) werden excluded
  - Wenn KEIN Parent vorhanden ist: _p01 bleibt (wird als Ersatz-Original behandelt),
    alle _p02+ werden excluded
  - --apply nötig um Änderungen zu persistieren (ohne: Dry-Run)
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select, update

from app.core.db import SessionLocal
from app.models.mail_stage import MailStageAttachment

_SPLIT_RE = re.compile(r'^(.+)_p(\d+)(\.[^.]+)$', re.IGNORECASE)


def _base_name(filename: str) -> tuple[str | None, int | None, str | None]:
    """Gibt (base, page_nr, ext) zurück oder (None, None, None)."""
    m = _SPLIT_RE.match(filename)
    if not m:
        return None, None, None
    return m.group(1), int(m.group(2)), m.group(3)


def run(apply: bool) -> None:
    with SessionLocal() as db:
        rows = db.execute(
            select(
                MailStageAttachment.id,
                MailStageAttachment.mail_stage_item_id,
                MailStageAttachment.attachment_name,
                MailStageAttachment.exclude_from_commit,
                MailStageAttachment.exclude_reason_code,
            ).where(
                MailStageAttachment.deleted_at.is_(None),
                MailStageAttachment.attachment_name.op('~*')(r'_p\d+\.[^.]+$'),
            )
        ).all()

        # Alle Attachment-Namen pro Item-ID laden für den Parent-Check
        all_names_by_item: dict[str, set[str]] = {}
        all_rows_by_item = db.execute(
            select(
                MailStageAttachment.mail_stage_item_id,
                MailStageAttachment.attachment_name,
            ).where(MailStageAttachment.deleted_at.is_(None))
        ).all()
        for r in all_rows_by_item:
            iid = str(r.mail_stage_item_id)
            all_names_by_item.setdefault(iid, set()).add(
                str(r.attachment_name or "").lower()
            )

        to_exclude: list[str] = []
        skipped: list[str] = []

        for row in rows:
            fname = str(row.attachment_name or "")
            base, page_nr, ext = _base_name(fname)
            if base is None:
                continue
            iid = str(row.mail_stage_item_id)
            item_names = all_names_by_item.get(iid, set())
            parent_exists = (base.lower() + (ext or "").lower()) in item_names

            if parent_exists:
                # Alle _pNN haben ein Original → alle ausschließen
                to_exclude.append(str(row.id))
                print(
                    f"[EXCLUDE] item={iid[:8]}… "
                    f"'{fname}' (parent vorhanden, page={page_nr})"
                )
            elif page_nr is not None and page_nr >= 2:
                # Kein Original, aber p02+ → ausschließen (p01 bleibt als Ersatz-Original)
                to_exclude.append(str(row.id))
                print(
                    f"[EXCLUDE] item={iid[:8]}… "
                    f"'{fname}' (kein Original, p{page_nr:02d}+ excluded)"
                )
            else:
                skipped.append(str(row.id))
                print(
                    f"[KEEP]    item={iid[:8]}… "
                    f"'{fname}' (kein Original, p01 bleibt als Ersatz-Original)"
                )

        print(f"\nSummary: {len(to_exclude)} zu excludieren, {len(skipped)} bleiben.")

        if not to_exclude:
            print("Nichts zu tun.")
            return

        if not apply:
            print("\n[DRY-RUN] --apply fehlt → keine Änderungen persistiert.")
            return

        db.execute(
            update(MailStageAttachment)
            .where(MailStageAttachment.id.in_(to_exclude))
            .values(
                exclude_from_commit=True,
                exclude_reason_code="legacy_split_fragment",
            )
        )
        db.commit()
        print(f"\n[APPLIED] {len(to_exclude)} Fragmente markiert.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Legacy Split-Fragment Cleanup")
    parser.add_argument("--apply", action="store_true", help="Änderungen persistieren")
    args = parser.parse_args()
    run(apply=args.apply)
