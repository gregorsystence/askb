#!/usr/bin/env python3
"""Send address-correction mails to subcontractors (Graph) — script only.

Usage:
  PYTHONPATH=/root/askb/backend python scripts/send_su_address_correction_emails.py --test-to gregor.anthes@askb.eu
  PYTHONPATH=/root/askb/backend python scripts/send_su_address_correction_emails.py --apply
"""
from __future__ import annotations

import argparse
import html
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.models.contractor import Contractor
from app.models.document_invoice import DocumentInvoice
from app.tools.email.graph_send import send_mail

CORRECT_ADDRESS = """ASKB Anlagenservice
Kai Bischoff
Heidestraße 24a
06901 Kemberg, Deutschland"""


def _extract_wrong_askb_block(text: str) -> str | None:
    lines = [ln.strip() for ln in re.split(r"[\n\r]+", text or "") if ln.strip()]
    for idx, line in enumerate(lines):
        if re.search(r"askb\s+anlad", line, flags=re.I):
            start = idx
        elif re.search(r"^askb\s*$", line, flags=re.I) and idx + 1 < len(lines) and re.search(r"anlagen", lines[idx + 1], flags=re.I):
            start = idx
        elif re.search(r"^anlagenservice\s*$", line, flags=re.I) and idx + 2 < len(lines) and re.search(r"06901", lines[idx + 2]):
            start = idx
        else:
            continue
        block: list[str] = [re.sub(r"\*+", "", lines[start]).strip()]
        if re.search(r"^askb\s*$", block[0], flags=re.I) and start + 1 < len(lines):
            block = [re.sub(r"\*+", "", lines[start + 1]).strip()]
            start += 1
        for nxt in lines[start + 1 : start + 7]:
            low = nxt.lower()
            if re.search(
                r"(sprzedaw|verkauf|seller|poz\.|position|leistung|reverse charge|ksef|ust\s*id|§|menge|einzelpreis|\|)",
                low,
            ):
                break
            cleaned = re.sub(r"\*+", "", nxt).strip()
            if cleaned:
                block.append(cleaned)
        joined = "\n".join(block).strip()
        if joined and joined.lower().replace(" ", "") != CORRECT_ADDRESS.lower().replace(" ", "").replace("kaibischoff", ""):
            return joined
    return None


def _collect_contractor_wrong_addresses(db) -> list[dict]:
    rows = db.execute(
        select(DocumentInvoice).where(
            DocumentInvoice.deleted_at.is_(None),
            DocumentInvoice.sender_type == "subunternehmer",
        )
    ).scalars().all()
    by_contractor: dict[str, dict] = {}
    for row in rows:
        ref = str(row.sender_reference_id or "").strip()
        if not ref:
            continue
        text = (row.invoice_text_german or row.invoices_text_original or "").strip()
        wrong = _extract_wrong_askb_block(text)
        if not wrong:
            continue
        bucket = by_contractor.setdefault(
            ref,
            {
                "contractor_id": ref,
                "wrong_samples": set(),
                "invoice_nrs": set(),
            },
        )
        bucket["wrong_samples"].add(wrong)
        if row.invoice_nr:
            bucket["invoice_nrs"].add(str(row.invoice_nr))

    out: list[dict] = []
    for ref, data in by_contractor.items():
        contractor = db.get(Contractor, ref)
        if contractor is None or contractor.deleted_at is not None:
            continue
        emails = [
            e.strip()
            for e in (
                contractor.contractor_email,
                contractor.contractor_email_alt_1,
                contractor.contractor_email_alt_2,
            )
            if e and str(e).strip()
        ]
        if not emails:
            continue
        first = (contractor.contractor_first_name or "").strip() or (contractor.contractor_name or "Subunternehmer")
        wrong_text = sorted(data["wrong_samples"], key=len)[0]
        out.append(
            {
                "contractor_id": ref,
                "name": contractor.contractor_name,
                "first_name": first,
                "email": emails[0],
                "wrong_address": wrong_text,
                "invoice_nrs": sorted(data["invoice_nrs"]),
            }
        )
    out.sort(key=lambda x: x["name"] or "")
    return out


def _render_body(first_name: str, wrong_address: str) -> str:
    wrong_html = html.escape(wrong_address).replace("\n", "<br/>")
    correct_html = html.escape(CORRECT_ADDRESS).replace("\n", "<br/>")
    return f"""
<p>Hallo {html.escape(first_name)},</p>
<p>Bitte überprüfe in Deinem Rechnungsprogramm, dass die Firmenanschrift in allen Rechnungen an mich stimmen.</p>
<p>Die richtige Anschrift ist:</p>
<p><strong>{correct_html}</strong></p>
<p>Du schreibst aktuell folgendes:</p>
<blockquote style="border-left:3px solid #ccc;padding-left:12px;color:#444">{wrong_html}</blockquote>
<p>Vielen Dank<br/>Kai</p>
"""


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--test-to", help="Send one preview mail to this address (all contractors listed in body).")
    parser.add_argument("--apply", action="store_true", help="Send individual mails to subcontractor addresses.")
    args = parser.parse_args()
    settings = get_settings()
    mailbox = settings.ms_graph_mailbox_user or "kai@askb.eu"

    with SessionLocal() as db:
        items = _collect_contractor_wrong_addresses(db)

    if not items:
        print("No wrong ASKB address blocks found in invoice texts.")
        return

    if args.test_to:
        sections = []
        for item in items:
            sections.append(
                f"<h3>{html.escape(item['name'] or '')} → {html.escape(item['email'] or '')}</h3>"
                + _render_body(item["first_name"], item["wrong_address"])
                + f"<p><em>Rechnungen: {html.escape(', '.join(item['invoice_nrs'][:8]))}</em></p><hr/>"
            )
        body = (
            "<p><strong>TEST-Vorschau — Adresskorrektur-Mails an Subunternehmer</strong></p>"
            + "".join(sections)
        )
        send_mail(
            mailbox=mailbox,
            to=[args.test_to.strip()],
            subject="[TEST] SU-Rechnungen: Firmenanschrift prüfen",
            body_html=body,
        )
        print(f"Sent test preview to {args.test_to} ({len(items)} contractors)")
        return

    if not args.apply:
        print("AUDIT — would send:")
        for item in items:
            print(f"- {item['name']} <{item['email']}> wrong={item['wrong_address'][:60]!r}...")
        print("Use --test-to or --apply")
        return

    for item in items:
        send_mail(
            mailbox=mailbox,
            to=[item["email"]],
            subject="Bitte Firmenanschrift in Rechnungen prüfen",
            body_html=_render_body(item["first_name"], item["wrong_address"]),
        )
        print(f"Sent to {item['name']} <{item['email']}>")


if __name__ == "__main__":
    main()
