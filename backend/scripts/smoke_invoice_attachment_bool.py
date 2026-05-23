"""Smoke tests for invoice_attachment_bool extraction (Anhang 116-03-26)."""
from __future__ import annotations

import subprocess
import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.services.matchers.invoice_attachment_bool import evaluate, extract_invoice_attachment_fields
from app.services.matchers.types import InputContext


FIXTURE_PDF = (
    ROOT.parent
    / "datastore/raw/email/kaiaskbeu/aamkage4odiyngrhlwmzntmtndq3zi1hy2m2lwqyytyyzgq1mda1nqbgaaaaaaa6nqpltx4rbfdfurvgfjtbwd6axp4zqdvq7phxgsdacyvaaaaaaejaad6axp4zqdvq7phxgsdacyvaaaisuvnaaa/Anhang_RG-NR_116-03-26.pdf"
)


def _fixture_text() -> str:
    proc = subprocess.run(["pdftotext", str(FIXTURE_PDF), "-"], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr
    return proc.stdout


def test_invoice_attachment_bool_116_03_26() -> None:
    text = _fixture_text()
    fields = extract_invoice_attachment_fields(text)
    assert fields["invoice_nr"] == "116-03-26"
    assert fields["bestellnummer"] == "677113004"
    assert fields["projektnummer"] == "677017169-300"
    assert fields["kostenart"] == "5000"
    assert Decimal(str(fields["value_net_euro"])) == Decimal("16608.00")
    assert len(fields.get("line_items") or []) == 4

    decision = evaluate(
        InputContext(
            doc_type_code="invoice_attachment",
            text_original=text,
            attachment_filename="Anhang_RG-NR_116-03-26.pdf",
        )
    )
    assert decision.accepted_fields["invoice_nr"] == "116-03-26"
    assert decision.accepted_fields["bestellnummer"] == "677113004"
    assert decision.accepted_fields["projektnummer"] == "677017169-300"
    assert Decimal(str(decision.accepted_fields["value_net_euro"])) == Decimal("16608.00")
    assert "line_items_sum_mismatch" not in decision.validation_flags


if __name__ == "__main__":
    test_invoice_attachment_bool_116_03_26()
    print("smoke_invoice_attachment_bool: OK")
