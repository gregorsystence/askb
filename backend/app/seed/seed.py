"""Idempotent seed script.

Seeds:
- All 13 document types (Sec. 3.6) with German labels and default flags.
- An admin user, when --admin email + --password are provided.

Usage:
    python -m app.seed.seed                                # only document_types
    python -m app.seed.seed --admin admin@askb.eu --password 'StrongPass1!'
"""
from __future__ import annotations

import argparse
import sys

from sqlalchemy import select

from app.core.db import SessionLocal
from app.core.security import hash_password
from app.models._base import DocumentTypeCode, UserRole
from app.models.document import DocumentType
from app.models.user import User


DOCUMENT_TYPE_SEEDS: list[dict] = [
    {
        "code": DocumentTypeCode.a1.value,
        "label_de": "A1 Bescheinigung",
        "has_expiry": True,
        "is_mandatory_default": True,
    },
    {
        "code": DocumentTypeCode.first_aid_certificate.value,
        "label_de": "Ersthelferbescheinigung",
        "has_expiry": True,
        "is_mandatory_default": False,
    },
    {
        "code": DocumentTypeCode.trade_registration.value,
        "label_de": "Gewerbeanmeldung",
        "has_expiry": False,
        "is_mandatory_default": False,
    },
    {
        "code": DocumentTypeCode.forklift_license.value,
        "label_de": "Staplerschein",
        "has_expiry": True,
        "is_mandatory_default": True,
    },
    {
        "code": DocumentTypeCode.welder_pass.value,
        "label_de": "Schweisserpass",
        "has_expiry": True,
        "is_mandatory_default": True,
    },
    {
        "code": DocumentTypeCode.lift_platform_license.value,
        "label_de": "Hebebuehnenschein",
        "has_expiry": False,
        "is_mandatory_default": True,
    },
    {
        "code": DocumentTypeCode.insurance.value,
        "label_de": "Versicherungsnachweis",
        "has_expiry": True,
        "is_mandatory_default": True,
    },
    {
        "code": DocumentTypeCode.contract.value,
        "label_de": "Vertrag",
        "has_expiry": True,
        "is_mandatory_default": False,
        "storage_data_table": "documents_contracts",
        "allowed_entity_kinds": ["lieferant", "kunde", "mandant"],
    },
    *[
        {
            "code": _code,
            "label_de": _label,
            "has_expiry": False,
            "is_mandatory_default": False,
            "storage_data_table": "documents_contracts",
            "allowed_entity_kinds": ["kunde", "kundenkontakt", "subunternehmer", "subunternehmerkontakt", "mandant"],
        }
        for _code, _label in (
            (DocumentTypeCode.werkvertrag.value, "Werkvertrag"),
            (DocumentTypeCode.rahmenvertrag.value, "Rahmenvertrag"),
            (DocumentTypeCode.nda.value, "Geheimhaltungsvereinbarung (NDA)"),
            (DocumentTypeCode.contract_amendment.value, "Vertragsnachtrag / Ergänzung"),
            (DocumentTypeCode.equipmentliste.value, "Equipmentliste"),
            (DocumentTypeCode.ehs_terms.value, "EHS-Bestimmungen"),
            (DocumentTypeCode.agb_subcontractor.value, "Allgemeine Vertragsbedingungen Nachunternehmer"),
            (DocumentTypeCode.workpackage.value, "Workpackage"),
        )
    ],
    {
        "code": DocumentTypeCode.purchase_order.value,
        "label_de": "Bestellung",
        "has_expiry": False,
        "is_mandatory_default": False,
        "storage_data_table": "documents_orders",
        "allowed_entity_kinds": ["kunde", "kundenkontakt", "mandant", "subunternehmer"],
    },
    {
        "code": DocumentTypeCode.subcontractor_invoice.value,
        "label_de": "Subunternehmerrechnung",
        "has_expiry": False,
        "is_mandatory_default": False,
        "storage_data_table": "documents_invoices",
    },
    {
        "code": DocumentTypeCode.customer_timesheet.value,
        "label_de": "Kundenstundenzettel",
        "has_expiry": False,
        "is_mandatory_default": False,
    },
    {
        "code": DocumentTypeCode.subcontractor_timesheet.value,
        "label_de": "Subunternehmer-Stundenabrechnung",
        "has_expiry": False,
        "is_mandatory_default": False,
    },
    {
        "code": DocumentTypeCode.internal_timesheet.value,
        "label_de": "Stundenabrechnung intern",
        "has_expiry": False,
        "is_mandatory_default": False,
        "storage_data_table": "documents_timesheets",
    },
    {
        "code": DocumentTypeCode.stundenzettel.value,
        "label_de": "Stundenzettel",
        "has_expiry": False,
        "is_mandatory_default": False,
        "storage_data_table": "documents_timesheets",
    },
    {
        "code": DocumentTypeCode.supplier_invoice.value,
        "label_de": "Lieferantenrechnung",
        "has_expiry": False,
        "is_mandatory_default": False,
        "storage_data_table": "documents_invoices",
    },
    {
        "code": DocumentTypeCode.bank_statement.value,
        "label_de": "Kontoauszuege",
        "has_expiry": False,
        "is_mandatory_default": False,
    },
    {
        "code": DocumentTypeCode.mahnung.value,
        "label_de": "Mahnung",
        "has_expiry": True,
        "is_mandatory_default": False,
        "storage_data_table": "documents_invoices",
    },
    {
        "code": DocumentTypeCode.emailnewsletter.value,
        "label_de": "Emailnewsletter",
        "has_expiry": False,
        "is_mandatory_default": False,
        "storage_data_table": "documents_email",
    },
    {
        "code": DocumentTypeCode.emailcustomers.value,
        "label_de": "Email Kunden",
        "has_expiry": False,
        "is_mandatory_default": False,
        "storage_data_table": "documents_email",
    },
    {
        "code": DocumentTypeCode.emailsuppliers.value,
        "label_de": "Email Lieferanten",
        "has_expiry": False,
        "is_mandatory_default": False,
        "storage_data_table": "documents_email",
    },
    {
        "code": DocumentTypeCode.emailcontractors.value,
        "label_de": "Email Subunternehmer",
        "has_expiry": False,
        "is_mandatory_default": False,
        "storage_data_table": "documents_email",
    },
    {
        "code": DocumentTypeCode.emailteam.value,
        "label_de": "E-Mail Team",
        "has_expiry": False,
        "is_mandatory_default": False,
        "storage_data_table": "documents_email",
    },
    {
        "code": DocumentTypeCode.abwesenheitsnotiz.value,
        "label_de": "Abwesenheitsnotiz",
        "has_expiry": False,
        "is_mandatory_default": False,
        "storage_data_table": "documents_email",
    },
    {
        "code": DocumentTypeCode.su_scheine.value,
        "label_de": "SU-Scheine",
        "has_expiry": False,
        "is_mandatory_default": False,
        "allowed_entity_kinds": ["subunternehmer"],
    },
    {
        "code": DocumentTypeCode.construction_plan.value,
        "label_de": "Baustellenplan / Plan",
        "has_expiry": False,
        "is_mandatory_default": False,
        "storage_data_table": "documents_projects",
        "allowed_entity_kinds": ["kunde", "kundenkontakt", "mandant", "subunternehmer"],
    },
    {
        "code": DocumentTypeCode.other_proof.value,
        "label_de": "Sonstiger Nachweis",
        "has_expiry": True,
        "is_mandatory_default": False,
    },
    {
        "code": DocumentTypeCode.other.value,
        "label_de": "Sonstiges Dokument",
        "has_expiry": False,
        "is_mandatory_default": False,
        "storage_data_table": "documents_other",
    },
]

DEFAULT_USER_SEEDS: list[dict[str, str]] = [
    {
        "full_name": "Kai Bischoff",
        "email": "kai@askb.eu",
        "password": "ASKBKaiDabei-2026",
        "role": UserRole.admin.value,
    },
    {
        "full_name": "Gregor Anthes",
        "email": "gregor.anthes@askb.eu",
        "password": "-Blume_9988-",
        "role": UserRole.admin.value,
    },
]


def seed_document_types() -> tuple[int, int]:
    created = 0
    updated = 0
    with SessionLocal() as db:
        for seed_entry in DOCUMENT_TYPE_SEEDS:
            entry = {
                **seed_entry,
                "file_format": str(seed_entry.get("file_format") or "PDF").upper(),
                "storage_data_table": str(seed_entry.get("storage_data_table") or "documents"),
                "storage_target_table": str(seed_entry.get("storage_data_table") or "documents"),
            }
            existing = db.execute(
                select(DocumentType).where(DocumentType.code == entry["code"])
            ).scalar_one_or_none()
            if existing is None:
                db.add(DocumentType(**entry))
                created += 1
            else:
                changed = False
                for key, value in entry.items():
                    if getattr(existing, key) != value:
                        setattr(existing, key, value)
                        changed = True
                if changed:
                    updated += 1
        db.commit()
    return created, updated


def seed_admin(email: str, password: str, full_name: str) -> str:
    email_l = email.lower().strip()
    with SessionLocal() as db:
        existing = db.execute(
            select(User).where(User.email == email_l)
        ).scalar_one_or_none()
        if existing:
            existing.password_hash = hash_password(password)
            existing.full_name = full_name or existing.full_name
            existing.role = UserRole.admin.value
            existing.is_active = True
            db.commit()
            return "updated"
        db.add(
            User(
                email=email_l,
                password_hash=hash_password(password),
                full_name=full_name or email_l,
                role=UserRole.admin.value,
                is_active=True,
            )
        )
        db.commit()
        return "created"


def seed_default_users() -> tuple[int, int]:
    created = 0
    updated = 0
    with SessionLocal() as db:
        for entry in DEFAULT_USER_SEEDS:
            email_l = entry["email"].lower().strip()
            existing = db.execute(
                select(User).where(User.email == email_l)
            ).scalar_one_or_none()

            if existing is None:
                db.add(
                    User(
                        email=email_l,
                        password_hash=hash_password(entry["password"]),
                        full_name=entry["full_name"],
                        role=entry["role"],
                        is_active=True,
                    )
                )
                created += 1
                continue

            changed = False
            if existing.full_name != entry["full_name"]:
                existing.full_name = entry["full_name"]
                changed = True
            if existing.role != entry["role"]:
                existing.role = entry["role"]
                changed = True
            if not existing.is_active:
                existing.is_active = True
                changed = True

            # Always refresh hash from canonical seed password.
            existing.password_hash = hash_password(entry["password"])
            changed = True

            if changed:
                updated += 1

        db.commit()
    return created, updated


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Seed ASKB base data.")
    parser.add_argument("--admin", dest="admin_email", help="Admin email to create or update.")
    parser.add_argument("--password", dest="admin_password", help="Admin password.")
    parser.add_argument(
        "--name",
        dest="admin_name",
        default="ASKB Admin",
        help="Admin full name (default: 'ASKB Admin').",
    )
    parser.add_argument(
        "--skip-document-types",
        action="store_true",
        help="Do not seed document_types.",
    )
    args = parser.parse_args(argv)

    if not args.skip_document_types:
        created, updated = seed_document_types()
        print(f"[seed] document_types: created={created} updated={updated}")

    users_created, users_updated = seed_default_users()
    print(f"[seed] default users: created={users_created} updated={users_updated}")

    if args.admin_email and args.admin_password:
        result = seed_admin(args.admin_email, args.admin_password, args.admin_name)
        print(f"[seed] admin user '{args.admin_email}': {result}")
    elif args.admin_email or args.admin_password:
        parser.error("--admin and --password must be provided together.")

    return 0


if __name__ == "__main__":
    sys.exit(main())
