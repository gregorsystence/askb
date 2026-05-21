"""Backfill customers.customer_domain from contact emails and note URLs."""
from __future__ import annotations

import argparse
import re
import sys
from collections import Counter
from pathlib import Path
from urllib.parse import urlparse

from sqlalchemy import select

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.db import SessionLocal  # noqa: E402
from app.models.customer import Customer  # noqa: E402
from app.models.customer_contact import CustomerContact  # noqa: E402
from app.services.matchers.email_bool import extract_email_domain, normalize_email_domain  # noqa: E402

_GENERIC_DOMAINS = {
    "gmail.com",
    "googlemail.com",
    "gmx.de",
    "gmx.net",
    "web.de",
    "yahoo.com",
    "yahoo.de",
    "hotmail.com",
    "outlook.com",
    "outlook.de",
    "icloud.com",
    "t-online.de",
    "live.com",
    "aol.com",
    "mail.de",
    "proton.me",
    "protonmail.com",
}

_URL_RE = re.compile(r"https?://[^\s<>'\"]+", re.I)


def _domain_from_url(value: str) -> str | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    if not raw.startswith(("http://", "https://")):
        raw = f"https://{raw.lstrip('/')}"
    host = urlparse(raw).hostname
    if not host:
        return None
    return normalize_email_domain(host)


def _domains_from_notes(notes: str | None) -> list[str]:
    out: list[str] = []
    for match in _URL_RE.finditer(str(notes or "")):
        domain = _domain_from_url(match.group(0))
        if domain and domain not in _GENERIC_DOMAINS:
            out.append(domain)
    return out


def _pick_domain(counter: Counter[str]) -> str | None:
    for domain, _count in counter.most_common():
        if domain and domain not in _GENERIC_DOMAINS:
            return domain
    return None


def infer_customer_domain(*, contact_emails: list[str | None], notes: str | None) -> str | None:
    contact_domains = Counter(
        domain
        for email in contact_emails
        if (domain := extract_email_domain(email)) and domain not in _GENERIC_DOMAINS
    )
    note_domains = Counter(_domains_from_notes(notes))
    if contact_domains:
        return _pick_domain(contact_domains)
    if note_domains:
        return _pick_domain(note_domains)
    return None


def main() -> None:
    parser = argparse.ArgumentParser(description="Backfill customers.customer_domain")
    parser.add_argument("--apply", action="store_true", help="Persist changes (default: dry-run)")
    args = parser.parse_args()

    db = SessionLocal()
    updated = 0
    skipped = 0
    try:
        customers = db.execute(select(Customer).where(Customer.deleted_at.is_(None))).scalars().all()
        contacts = db.execute(select(CustomerContact).where(CustomerContact.deleted_at.is_(None))).scalars().all()
        contacts_by_customer: dict[str, list[CustomerContact]] = {}
        for contact in contacts:
            key = str(contact.customer_id)
            contacts_by_customer.setdefault(key, []).append(contact)

        for customer in customers:
            if str(customer.customer_domain or "").strip():
                skipped += 1
                continue
            inferred = infer_customer_domain(
                contact_emails=[c.email for c in contacts_by_customer.get(str(customer.id), [])],
                notes=customer.notes,
            )
            if not inferred:
                skipped += 1
                continue
            print(f"{'APPLY' if args.apply else 'DRY'} {customer.company_name}: {inferred}")
            if args.apply:
                customer.customer_domain = inferred
                updated += 1
            else:
                updated += 1

        if args.apply:
            db.commit()
        print(f"Done. candidates={updated} skipped={skipped}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
