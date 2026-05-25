#!/usr/bin/env python3
"""Smoke: domain identity fallback in resolve_identity_candidates when exact email misses."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.core.db import SessionLocal
from app.services.matchers.email_bool import pick_p1_identity_candidate, resolve_identity_candidates


def test_bueromarkt_domain_fallback() -> None:
    db = SessionLocal()
    try:
        email = "paketinfo@bueromarkt-ag.de"
        candidates = resolve_identity_candidates(
            db,
            sender_email=email,
            sender_name="Paketinfo",
            subject="Rechnung",
            body_preview="",
            signature_text=None,
            attachment_names=["invoice.pdf"],
        )
        assert candidates, f"expected domain fallback candidates for {email}"
        assert not any(str(c.get("source") or "") == "exact_email" for c in candidates)
        assert any(str(c.get("source") or "") == "domain" for c in candidates)
        best, conflict = pick_p1_identity_candidate(candidates)
        assert not conflict, candidates
        assert best is not None
        assert str(best.get("kind") or "") == "lieferant"
        assert "böttcher" in str(best.get("label") or "").lower() or "boettcher" in str(best.get("label") or "").lower()
    finally:
        db.close()


def test_exact_email_blocks_domain() -> None:
    db = SessionLocal()
    try:
        email = "miras.s@wp.pl"
        candidates = resolve_identity_candidates(
            db,
            sender_email=email,
            sender_name=None,
            subject="",
            body_preview="",
            signature_text=None,
            attachment_names=[],
        )
        assert candidates
        assert any(str(c.get("source") or "") == "exact_email" for c in candidates)
        assert not any(str(c.get("source") or "") == "domain" for c in candidates)
    finally:
        db.close()


def main() -> int:
    test_bueromarkt_domain_fallback()
    test_exact_email_blocks_domain()
    print("smoke_domain_identity_fallback_candidates: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
