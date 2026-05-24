#!/usr/bin/env python3
"""Mirror _classify_message_fallback branches into matching_rules (priority 100–199).

Dry-run by default. Legacy code in email_bool.py remains authoritative until HM-06.

Run:
  cd backend && ./.venv/bin/python scripts/migrate_message_fallback_to_matching_rules.py
  cd backend && ./.venv/bin/python scripts/migrate_message_fallback_to_matching_rules.py --apply
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import uuid
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.core.db import SessionLocal
from app.models.matching_rule import MatchingRule

# Mirror of email_bool._classify_message_fallback (lines 1787–1875).
FALLBACK_RULES: list[dict[str, Any]] = [
    {
        "id": "HM-FB-01",
        "priority": 100,
        "conditions": {
            "haystack_contains_any": [
                "formular a1",
                "a1-bescheinigung",
                "a1 bescheinigung",
                "formularz a1",
                "zaświadczenie a1",
                "zaswiadczenie a1",
                "certificate a1",
            ],
            "haystack_regex": r"\ba1\b",
        },
        "actions": {"doc_type_code": "a1", "validate": True},
    },
    {
        "id": "HM-FB-02",
        "priority": 101,
        "conditions": {"haystack_contains_any": ["ersthelfer", "first aid", "pierwsza pomoc", "pierwszej pomocy"]},
        "actions": {"doc_type_code": "first_aid_certificate"},
    },
    {
        "id": "HM-FB-03",
        "priority": 102,
        "conditions": {"haystack_contains_any": ["gewerbeanmeldung", "dzialalnosc gospodarcza", "trade registration"]},
        "actions": {"doc_type_code": "trade_registration"},
    },
    {
        "id": "HM-FB-04a",
        "priority": 103,
        "conditions": {
            "haystack_contains_any": ["rechnung", "invoice", "faktura", "fv/", "fv "],
            "haystack_contains_any_extra": ["subunternehmer", "su"],
        },
        "actions": {"doc_type_code": "subcontractor_invoice"},
    },
    {
        "id": "HM-FB-04b",
        "priority": 104,
        "conditions": {
            "haystack_contains_any": ["rechnung", "invoice", "faktura", "fv/", "fv "],
            "sender_domain_suffix": ".pl",
            "sender_domain_in": ["wp.pl", "onet.pl", "interia.pl", "o2.pl", "gazeta.pl", "op.pl", "tlen.pl", "vp.pl", "wp.eu"],
            "haystack_contains_any_extra": ["faktura", "sprzedawca", "nabywca", "nip", "rachunek"],
            "match_mode": "invoice_polish_or_signals",
        },
        "actions": {"doc_type_code": "subcontractor_invoice"},
    },
    {
        "id": "HM-FB-04c",
        "priority": 105,
        "conditions": {"haystack_contains_any": ["rechnung", "invoice", "faktura", "fv/", "fv "]},
        "actions": {"doc_type_code": "supplier_invoice"},
    },
    {
        "id": "HM-FB-05",
        "priority": 106,
        "conditions": {
            "haystack_contains_any": [
                "steuerbescheinigung",
                "steuerbescheid",
                "steuerschuldnerschaft",
                "freistellungsbescheinigung",
                "bescheinigung in steuersachen",
                "umsatzsteuer-identifikationsnummer",
                "ust-id",
                "steuer-id",
                "identifikationsnummer aktiviert",
                "finanzamt",
                "urzad skarbowy",
                "§13b",
                "§ 13b",
            ]
        },
        "actions": {"doc_type_code": "tax_certificate"},
    },
    {
        "id": "HM-FB-06",
        "priority": 107,
        "conditions": {"haystack_contains_any": ["versicherung", "insurance", "oc polisa", "polisa"]},
        "actions": {"doc_type_code": "insurance"},
    },
    {
        "id": "HM-FB-07",
        "priority": 108,
        "conditions": {"haystack_contains_any": ["staplerschein", "forklift", "wozek widlowy"]},
        "actions": {"doc_type_code": "forklift_license"},
    },
    {
        "id": "HM-FB-08",
        "priority": 109,
        "conditions": {
            "haystack_contains_any": [
                "hubarbeitsbühne",
                "hubarbeitsbuehne",
                "hebebühne",
                "hebebuehne",
                "arbeitsbühne",
                "arbeitsbuehne",
                "lift platform",
                "podest ruchomy",
            ]
        },
        "actions": {"doc_type_code": "lift_platform_license"},
    },
    {
        "id": "HM-FB-09",
        "priority": 110,
        "conditions": {
            "haystack_contains_any": [
                "schweisserpass",
                "schweißerpass",
                "schweisser",
                "schweißer",
                "spawacz",
                "welding certificate",
            ]
        },
        "actions": {"doc_type_code": "welder_pass"},
    },
    {
        "id": "HM-FB-10",
        "priority": 111,
        "conditions": {"haystack_contains_any": ["vertrag", "verträge", "contract", "rahmenvertrag"]},
        "actions": {"doc_type_code": "contract"},
    },
    {
        "id": "HM-FB-11a",
        "priority": 112,
        "conditions": {
            "haystack_contains_any": ["stundenzettel", "timesheet", "hours", "godziny"],
            "haystack_contains_any_extra": ["kunde", "customer"],
        },
        "actions": {"doc_type_code": "customer_timesheet"},
    },
    {
        "id": "HM-FB-11b",
        "priority": 113,
        "conditions": {"haystack_contains_any": ["stundenzettel", "timesheet", "hours", "godziny"]},
        "actions": {"doc_type_code": "subcontractor_timesheet"},
    },
    {
        "id": "HM-FB-12",
        "priority": 114,
        "conditions": {"haystack_contains_any": ["kontoauszug", "kontoumsätze", "kontoumsaetze", "bank statement"]},
        "actions": {"doc_type_code": "bank_statement"},
    },
    {
        "id": "HM-FB-13",
        "priority": 115,
        "conditions": {"haystack_contains_any": ["bestellung", "purchase order", "po-", "auftrag"]},
        "actions": {"doc_type_code": "purchase_order"},
    },
]

RULE_TYPE = "mail_doc_type_fallback"
SOURCE = "legacy_fb_mirror"


def _rule_fingerprint(rule: dict[str, Any]) -> str:
    payload = json.dumps(
        {"conditions": rule["conditions"], "actions": rule["actions"], "priority": rule["priority"]},
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def _existing_fingerprints(db) -> set[str]:
    try:
        rows = db.execute(
            select(MatchingRule.conditions, MatchingRule.actions, MatchingRule.priority).where(
                MatchingRule.rule_type == RULE_TYPE,
                MatchingRule.source == SOURCE,
                MatchingRule.deleted_at.is_(None),
            )
        ).all()
    except SQLAlchemyError as exc:
        print(f"warning: could not read matching_rules ({exc.__class__.__name__}); assuming empty")
        return set()
    fps: set[str] = set()
    for conditions, actions, priority in rows:
        payload = json.dumps(
            {"conditions": conditions or {}, "actions": actions or {}, "priority": int(priority or 0)},
            sort_keys=True,
            ensure_ascii=False,
        )
        fps.add(hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16])
    return fps


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="Insert missing matching_rules rows")
    args = parser.parse_args()

    db = SessionLocal()
    try:
        existing_fps = _existing_fingerprints(db)
        planned: list[dict[str, Any]] = []
        for rule in FALLBACK_RULES:
            fp = _rule_fingerprint(rule)
            if fp in existing_fps:
                continue
            planned.append({**rule, "fingerprint": fp})

        print(f"fallback rules defined: {len(FALLBACK_RULES)}")
        print(f"missing matching_rules rows: {len(planned)}")
        for rule in planned:
            print(
                f"  + [{rule['id']}] priority={rule['priority']} "
                f"-> {rule['actions'].get('doc_type_code')} ({rule['fingerprint']})"
            )

        if not args.apply:
            print("dry-run only (pass --apply to insert)")
            return 0

        try:
            inserted = 0
            for rule in planned:
                db.add(
                    MatchingRule(
                        id=uuid.uuid4(),
                        rule_type=RULE_TYPE,
                        conditions={**rule["conditions"], "_hm_id": rule["id"]},
                        actions=dict(rule["actions"]),
                        priority=int(rule["priority"]),
                        is_active=True,
                        source=SOURCE,
                    )
                )
                inserted += 1
            db.commit()
            print(f"inserted: {inserted}")
        except SQLAlchemyError as exc:
            db.rollback()
            print(f"apply failed: {exc.__class__.__name__}: {exc}")
            return 1
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
