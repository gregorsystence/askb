"""Smoke: poisoned invoice_preview_cached (foreign party) is detected as stale.

Guards against regression of the party-consistency staleness trigger added in
app.api.routes.mail_stage (_invoice_cache_party_conflicts). The trigger must:
  - flag a cached prefill whose sender_email belongs to a different entity than
    the matched incoming-invoice counterparty,
  - NOT flag a cached prefill whose sender matches a known counterparty email,
  - stay scoped to incoming subcontractor/supplier invoices.

Run: .venv/bin/python scripts/invoice_preview_cache_party_guard_smoke.py
"""
from __future__ import annotations

import sys
from types import SimpleNamespace

from app.api.routes.mail_stage import (
    _invoice_cache_has_legacy_party_source,
    _invoice_cache_party_conflicts,
    _item_identity_emails,
)
from app.core.db import SessionLocal


def _item(entity_kind, sender_email, entity_emails, prematch_id="ent-1"):
    entity = {}
    for idx, mail in enumerate(entity_emails):
        key = "contractor_email" if idx == 0 else f"contractor_email_alt_{idx}"
        entity[key] = mail
    return SimpleNamespace(
        entity_kind=entity_kind,
        sender_email=sender_email,
        prematch_entity_id=prematch_id,
        matching_reasons={
            "entscheidung": {"identity_match_basis": {"entity": entity}},
            "abgleich": {"identity_candidates": []},
        },
    )


def _cache(sender_email):
    return {"prefill": {"sender_email": sender_email, "value_gross_euro": "100.00"}}


def main() -> int:
    failures: list[str] = []
    db = SessionLocal()

    # 1) Poisoned cache: foreign sender -> stale
    item = _item("subunternehmer", "jaceksol10@wp.pl", ["jaseksol10@wp.pl", "jaceksol10@wp.pl"])
    if not _invoice_cache_party_conflicts(db, item, _cache("p.horbacz@wp.pl")):
        failures.append("poisoned foreign-sender cache was NOT flagged stale")

    # 2) Consistent cache (entity master email) -> not stale (stable after rebuild)
    if _invoice_cache_party_conflicts(db, item, _cache("jaseksol10@wp.pl")):
        failures.append("consistent entity-email cache was wrongly flagged stale")

    # 3) Cache sender == an entity-basis email -> not stale
    if _invoice_cache_party_conflicts(db, item, _cache("jaceksol10@wp.pl")):
        failures.append("consistent entity-basis cache was wrongly flagged stale")

    # 4) Out of scope: kunde entity -> never flagged
    kunde = _item("kunde", "info@kunde.de", ["info@kunde.de"])
    if _invoice_cache_party_conflicts(db, kunde, _cache("someone-else@x.de")):
        failures.append("kunde item was flagged (must be out of scope)")

    # 5) Empty cached sender -> not flagged
    if _invoice_cache_party_conflicts(db, item, _cache("")):
        failures.append("empty cached sender was flagged")

    # 6) identity email extraction picks up alt emails (entity, NOT mail sender)
    emails = _item_identity_emails(db, item)
    if "jaseksol10@wp.pl" not in emails or "jaceksol10@wp.pl" not in emails:
        failures.append(f"identity email extraction incomplete: {emails}")

    # 7) Dot-normalization + accountant forwarding: mail sender is an accountant, the
    #    cached invoice sender is the entity email with different local-part dotting.
    #    Must NOT flag (false-positive guard).
    fwd = _item("subunternehmer", "buchhaltung@kanzlei.de", ["nyk.damian@example.com"])
    if _invoice_cache_party_conflicts(db, fwd, _cache("nykdamian@example.com")):
        failures.append("dot-normalized entity email was wrongly flagged stale")
    if _invoice_cache_party_conflicts(db, fwd, _cache("nyk.damian@example.com")):
        failures.append("exact entity email was wrongly flagged stale")
    # still catches a genuinely foreign sender under forwarding
    if not _invoice_cache_party_conflicts(db, fwd, _cache("intruder@evil.com")):
        failures.append("foreign sender under forwarding was NOT flagged")

    db.close()

    # 7) legacy db_history party source on address field -> flagged (garbage residue)
    legacy_cache = {
        "prefill": {"sender_street": "Eur", "sender_plz": "2025", "sender_name": "Zawrotniak"},
        "field_meta": {
            "sender_street": {"source": "db_history"},
            "sender_plz": {"source": "db_history"},
            "sender_name": {"source": "db_entity"},
        },
    }
    if not _invoice_cache_has_legacy_party_source(legacy_cache):
        failures.append("legacy db_history party-source cache was NOT flagged")

    # 8) clean db_entity party source -> not flagged (stable after rebuild)
    clean_cache = {
        "prefill": {"sender_street": "Główna", "sender_plz": "59-730"},
        "field_meta": {
            "sender_street": {"source": "db_entity"},
            "sender_plz": {"source": "db_entity"},
        },
    }
    if _invoice_cache_has_legacy_party_source(clean_cache):
        failures.append("clean db_entity party-source cache was wrongly flagged")

    if failures:
        print("FAIL invoice_preview_cache_party_guard_smoke")
        for f in failures:
            print("  -", f)
        return 1
    print("OK invoice_preview_cache_party_guard_smoke (8 checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
