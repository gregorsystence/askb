"""Verify backend form schema keys match frontend form modules."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.forms.registry import list_form_codes, schema_for_form

REPO = ROOT.parent

FORM_TS_FILES = {
    "invoice_incoming": REPO / "frontend/src/forms/invoice_form.ts",
    "subschein": REPO / "frontend/src/forms/schein_form.ts",
    "add_account_data": REPO / "frontend/src/forms/account_form.ts",
    "add_address_data": REPO / "frontend/src/forms/address_form.ts",
    "add_contact_data": REPO / "frontend/src/forms/contact_form.ts",
}


def _extract_field_order(ts: str) -> list[str]:
    m = re.search(r"export const FIELD_ORDER = \[(.*?)\]", ts, re.DOTALL)
    if not m:
        return []
    return re.findall(r"'([^']+)'", m.group(1))


def main() -> int:
    violations: list[str] = []
    for form_code in list_form_codes():
        ts_path = FORM_TS_FILES.get(form_code)
        if ts_path is None or not ts_path.is_file():
            violations.append(f"missing:frontend_ts:{form_code}")
            continue
        fe_order = _extract_field_order(ts_path.read_text(encoding="utf-8"))
        be_schema = schema_for_form(form_code)
        if not be_schema:
            violations.append(f"missing:backend_schema:{form_code}")
            continue
        be_keys = [f["key"] for f in be_schema["fields"]]
        if be_keys != fe_order:
            violations.append(f"field_order_mismatch:{form_code}")
        if set(be_keys) != set(fe_order):
            violations.append(f"field_key_set_mismatch:{form_code}")
    out = {"violations": violations, "ok": not violations, "forms_checked": list_form_codes()}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 2 if violations else 0


if __name__ == "__main__":
    sys.exit(main())
