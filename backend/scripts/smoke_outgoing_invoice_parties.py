"""Smoke tests for outgoing invoice party resolution (116-03-26 fixture)."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models.mail_stage import MailStageItem
from app.services.matchers.invoice_bool import resolve_invoice_parties


FIXTURE_PDF = (
    ROOT.parent
    / "datastore/raw/email/kaiaskbeu/aamkage4odiyngrhlwmzntmtndq3zi1hy2m2lwqyytyyzgq1mda1nqbgaaaaaaa6nqpltx4rbfdfurvgfjtbwd6axp4zqdvq7phxgsdacyvaaaaaaejaad6axp4zqdvq7phxgsdacyvaaaisuvnaaa/RG-NR_116-03-26.pdf"
)


def _session():
    url = open("/root/askb/backend/.env").read().split("DATABASE_URL=")[1].split("\n")[0].strip().strip('"')
    return sessionmaker(bind=create_engine(url))()


def _fixture_text() -> str:
    proc = subprocess.run(["pdftotext", str(FIXTURE_PDF), "-"], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr
    return proc.stdout


def test_outgoing_invoice_parties_116_03_26() -> None:
    db = _session()
    text = _fixture_text()
    item = MailStageItem(
        mailbox="kai.bischoff@askb.eu",
        sender_email="kai.bischoff@askb.eu",
        sender_name="Kai Bischoff",
        entity_kind="mandant",
        classification_type="supplier_invoice",
    )
    item.matching_reasons = {
        "mail_direction": "sent",
        "recipient_addresses": ["info@exentec.de"],
    }
    result = resolve_invoice_parties(
        db,
        item=item,
        invoice_text=text,
        invoice_type="outgoing",
        matching_context={
            "direction": "sent",
            "counterparty_emails": ["info@exentec.de"],
        },
    )
    assert result["invoice_type"] == "outgoing"
    sender = result.get("sender_fields") or {}
    recipient = result.get("recipient_fields") or {}
    assert "ASKB" in str(sender.get("sender_company") or "").upper()
    assert "Exentec" in str(recipient.get("recipient_company") or "")
    assert str(recipient.get("recipient_plz") or "").strip() == "63863"
    assert "Eschau" in str(recipient.get("recipient_city") or "")
    assert result.get("mandant_id")
    assert result.get("customer_id")
    db.close()


if __name__ == "__main__":
    test_outgoing_invoice_parties_116_03_26()
    print("smoke_outgoing_invoice_parties: OK")
