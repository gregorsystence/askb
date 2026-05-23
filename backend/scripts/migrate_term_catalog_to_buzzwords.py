#!/usr/bin/env python3
"""Migrate hardcoded term_catalog entries to document_value_buzzwords (dry-run by default).

Run:
  cd backend && ./.venv/bin/python scripts/migrate_term_catalog_to_buzzwords.py
  cd backend && ./.venv/bin/python scripts/migrate_term_catalog_to_buzzwords.py --apply
  cd backend && ./.venv/bin/python scripts/migrate_term_catalog_to_buzzwords.py --verify-no-drift
"""
from __future__ import annotations

import argparse
import ast
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import select

from app.core.db import SessionLocal
from app.models.document_value_buzzword import DocumentValueBuzzword

# Mirror of email_bool._match_document_type_terms.term_catalog (Phase 2 migration source).
TERM_CATALOG: list[tuple[str, tuple[str, ...]]] = [
    ("a1", ("formular a1", "a1-bescheinigung", "a1 bescheinigung", "a1-formular", "formularz a1", "zaświadczenie a1", "zaswiadczenie a1", "certificate a1")),
    ("first_aid_certificate", ("ersthelfer", "first aid", "pierwsza pomoc", "pierwszej pomocy")),
    ("trade_registration", ("gewerbeanmeldung", "dzialalnosc gospodarcza", "trade registration")),
    (
        "tax_certificate",
        (
            "steuerbescheinigung",
            "steuerbescheid",
            "steuerschuldnerschaft",
            "freistellungsbescheinigung",
            "bescheinigung in steuersachen",
            "ust-id",
            "steuer-id",
            "finanzamt",
            "urzad skarbowy",
            "§13b",
            "§ 13b",
        ),
    ),
    ("insurance", ("versicherung", "insurance", "oc polisa", "polisa", "versicherungsbestätigung", "haftpflicht")),
    ("forklift_license", ("staplerschein", "forklift", "wozek widlowy", "gabelstapler")),
    ("lift_platform_license", ("hubarbeitsbühne", "hubarbeitsbuehne", "hebebühne", "hebebuehne", "arbeitsbühne", "arbeitsbuehne", "lift platform", "podest ruchomy")),
    ("welder_pass", ("schweisserpass", "schweißerpass", "schweisser", "schweißer", "spawacz", "welding certificate")),
    ("contract", ("vertrag", "verträge", "contract", "rahmenvertrag", "umowa")),
    ("customer_timesheet", ("customer timesheet", "timesheet customer", "kundenzeiten", "kundenstundenzettel")),
    (
        "subcontractor_timesheet",
        (
            "stundennachweise",
            "stundennachweis",
            "stundenzettel",
            "stundenliste",
            "stundenabrechnung",
            "timesheet",
            "godziny",
            "zeiterfassung",
            "arbeitszeiten",
        ),
    ),
    ("subcontractor_invoice", ("rechnung", "invoice", "faktura", "faktura nr", "fv/", "fv ", "rechnungskorrektur", "korrekturrechnung", "gutschrift", "credit note")),
    ("purchase_order", ("bestellung", "purchase order", "po-", "auftrag", "order number")),
    ("bank_statement", ("kontoauszug", "bank statement", "kontoumsätze", "kontoumsaetze")),
    ("order_attachment", ("anhang bestellung", "attachment order", "bestellung anhang")),
    ("contract_attachment", ("anhang vertrag", "attachment contract", "vertrag anhang")),
    ("construction_plan", ("baustellenplan", "bauplan", "construction plan")),
    ("su_scheine", ("su-schein", "su schein", "subunternehmer schein")),
]


def _field_key(doc_type_code: str) -> str:
    return f"doc_type_{doc_type_code}"


def _load_live_term_catalog() -> list[tuple[str, tuple[str, ...]]]:
    """Parse term_catalog from email_bool._match_document_type_terms (source of truth)."""
    email_bool_path = ROOT / "app" / "services" / "matchers" / "email_bool.py"
    source = email_bool_path.read_text(encoding="utf-8")
    module = ast.parse(source)
    fn_node: ast.FunctionDef | None = None
    for node in module.body:
        if isinstance(node, ast.FunctionDef) and node.name == "_match_document_type_terms":
            fn_node = node
            break
    if fn_node is None:
        raise RuntimeError("_match_document_type_terms not found in email_bool.py")
    for child in ast.walk(fn_node):
        if isinstance(child, ast.Assign):
            targets = child.targets
            value_node = child.value
        elif isinstance(child, ast.AnnAssign) and child.value is not None:
            targets = [child.target] if child.target is not None else []
            value_node = child.value
        else:
            continue
        for target in targets:
            if isinstance(target, ast.Name) and target.id == "term_catalog":
                value = ast.literal_eval(value_node)
                if isinstance(value, list):
                    return [(str(code), tuple(str(t) for t in terms)) for code, terms in value]
    raise RuntimeError("term_catalog not found in email_bool._match_document_type_terms")


def verify_no_drift() -> int:
    live = _load_live_term_catalog()
    if live == TERM_CATALOG:
        print("verify-no-drift: OK (TERM_CATALOG matches email_bool.py)")
        return 0

    live_map = {code: terms for code, terms in live}
    script_map = {code: terms for code, terms in TERM_CATALOG}
    print("verify-no-drift: DRIFT DETECTED")
    for code in sorted(set(live_map) | set(script_map)):
        live_terms = live_map.get(code)
        script_terms = script_map.get(code)
        if live_terms == script_terms:
            continue
        if live_terms is None:
            print(f"  missing in email_bool.py: {code} -> {script_terms}")
        elif script_terms is None:
            print(f"  missing in TERM_CATALOG script: {code} -> {live_terms}")
        else:
            print(f"  mismatch {code}: live={live_terms} script={script_terms}")
    return 1


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="Persist missing buzzword rows")
    parser.add_argument(
        "--verify-no-drift",
        action="store_true",
        help="Exit non-zero if TERM_CATALOG diverges from email_bool.py term_catalog",
    )
    args = parser.parse_args()

    if args.verify_no_drift:
        return verify_no_drift()

    db = SessionLocal()
    try:
        existing = {
            (row.field_key, row.pattern.lower().strip())
            for row in db.execute(
                select(DocumentValueBuzzword.field_key, DocumentValueBuzzword.pattern).where(
                    DocumentValueBuzzword.deleted_at.is_(None),
                    DocumentValueBuzzword.is_active.is_(True),
                )
            ).all()
        }
        planned: list[tuple[str, str, str]] = []
        for code, terms in TERM_CATALOG:
            field_key = _field_key(code)
            for term in terms:
                pattern = str(term).strip()
                if not pattern:
                    continue
                token = (field_key, pattern.lower())
                if token in existing:
                    continue
                planned.append((field_key, pattern, code))

        print(f"term_catalog codes: {len(TERM_CATALOG)}")
        print(f"missing buzzword rows: {len(planned)}")
        for field_key, pattern, code in planned[:20]:
            print(f"  + {field_key}: {pattern!r} ({code})")
        if len(planned) > 20:
            print(f"  ... and {len(planned) - 20} more")

        if not args.apply:
            print("dry-run only (pass --apply to insert)")
            return 0

        inserted = 0
        for field_key, pattern, _code in planned:
            db.add(
                DocumentValueBuzzword(
                    id=uuid.uuid4(),
                    field_key=field_key,
                    locale=None,
                    pattern=pattern,
                    priority=100,
                    is_regex=False,
                    is_active=True,
                )
            )
            inserted += 1
        db.commit()
        print(f"inserted: {inserted}")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
