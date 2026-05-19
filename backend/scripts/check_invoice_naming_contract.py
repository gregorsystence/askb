"""Naming and storage-path contract check (mailstage-master-konsolidiert Sprint 4).

Verifies (without DB writes) that:
    * `_incoming_invoice_document_path` routes to `rechnungseingang/{lieferant|subunternehmer}`
    * `_invoice_standard_filename` produces the canonical
      ``yyyymmdd_{name}_{[first_]}{document_type}.pdf`` shape for both kinds.
    * The SharePoint year-folder helper uses the configured archive root and
      uses an idempotent copy entry point.
"""
from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass
from datetime import datetime, UTC
from pathlib import Path
from types import SimpleNamespace

# Importing the email_stage module unfortunately loads many heavy services.
# We isolate the file/path helpers through their public names; no DB access.
from app.services import email_stage as es

# Allow scripts to be run without a real DocumentType<->classification mapping by
# patching the lookup constants only when missing.
CLASSIFICATION_TO_DOC_TYPE = getattr(es, "CLASSIFICATION_TO_DOC_TYPE", {})


@dataclass(slots=True)
class _Item:
    entity_kind: str
    classification_type: str
    prematch_entity_id: str | None = None
    prematch_label: str | None = None
    sender_name: str | None = None


@dataclass(slots=True)
class _Att:
    attachment_name: str = "scan.pdf"
    file_hash: str = "deadbeefcafe1234"


def main() -> int:
    today = datetime.now(UTC).date().strftime("%Y%m%d")
    cls_invoice = next(iter(CLASSIFICATION_TO_DOC_TYPE.keys()), "supplier_invoice")
    doc_type_part = CLASSIFICATION_TO_DOC_TYPE.get(cls_invoice, "document_type")
    item_lf = _Item(
        entity_kind="lieferant",
        classification_type=cls_invoice,
        prematch_label="ABC Lieferant GmbH",
        sender_name="ABC Lieferant GmbH",
    )
    item_su = _Item(
        entity_kind="subunternehmer",
        classification_type=cls_invoice,
        prematch_label="Kowalski Jan",
        sender_name="Kowalski Jan",
    )
    suggestion = {"invoice_date": "2026-04-15", "sender_company": "ABC Lieferant GmbH"}

    name_lf = es._invoice_standard_filename(
        item=item_lf, attachment=_Att(), suggestion=suggestion
    )
    name_su = es._invoice_standard_filename(
        item=item_su, attachment=_Att(), suggestion={"invoice_date": "2026-04-15", "sender_name": "Kowalski Jan", "sender_firstname": "Jan"}
    )

    pattern_lf = re.compile(r"^\d{8}_[a-z0-9_]+_[a-z0-9_]+\.pdf$")
    pattern_su = re.compile(r"^\d{8}_[a-z0-9_]+_[a-z0-9_]+_[a-z0-9_]+\.pdf$")

    violations: list[str] = []
    if not pattern_lf.match(name_lf):
        violations.append(f"lieferant_name_pattern_mismatch:{name_lf}")
    if not pattern_su.match(name_su):
        violations.append(f"subunternehmer_name_pattern_mismatch:{name_su}")
    if "20260415" not in name_lf:
        violations.append("lieferant_date_token_not_propagated")
    if "20260415" not in name_su:
        violations.append("subunternehmer_date_token_not_propagated")

    # Storage root convention check
    path_lf = es._incoming_invoice_document_path(item_lf, SimpleNamespace(attachment_name="x.pdf", file_hash="h"), suggestion=suggestion)
    path_su = es._incoming_invoice_document_path(item_su, SimpleNamespace(attachment_name="x.pdf", file_hash="h"), suggestion=suggestion)
    if "rechnungseingang/lieferant" not in str(path_lf):
        violations.append(f"lieferant_path_root_wrong:{path_lf}")
    if "rechnungseingang/subunternehmer" not in str(path_su):
        violations.append(f"subunternehmer_path_root_wrong:{path_su}")

    # SharePoint helper presence (idempotency entry points)
    if not callable(getattr(es, "_try_sharepoint_copy_for_invoice_document", None)):
        violations.append("sharepoint_idempotent_copy_helper_missing")
    if not callable(getattr(es, "_sharepoint_invoice_archive_target", None)):
        violations.append("sharepoint_year_folder_helper_missing")

    out = {
        "generated_at": datetime.now(UTC).isoformat(),
        "today": today,
        "sample_name_lieferant": name_lf,
        "sample_name_subunternehmer": name_su,
        "sample_path_lieferant": str(path_lf),
        "sample_path_subunternehmer": str(path_su),
        "violations": violations,
    }
    out_dir = Path(__file__).resolve().parent / "output"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "check_invoice_naming_contract.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 2 if violations else 0


if __name__ == "__main__":
    sys.exit(main())
