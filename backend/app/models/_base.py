"""Shared mixins, enums and column helpers for ASKB models."""
from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import DateTime, func, text
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column


def uuid_pk() -> Mapped[uuid.UUID]:
    """Primary key column using Postgres gen_random_uuid()."""
    return mapped_column(
        PGUUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class SoftDeleteMixin:
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )


# --- Enums ----------------------------------------------------------------


class UserRole(str, enum.Enum):
    admin = "admin"
    readonly = "readonly"


class EntityStatus(str, enum.Enum):
    active = "active"
    inactive = "inactive"
    unconfirmed = "unconfirmed"


class DocumentTypeCode(str, enum.Enum):
    a1 = "a1"
    first_aid_certificate = "first_aid_certificate"
    trade_registration = "trade_registration"
    forklift_license = "forklift_license"
    welder_pass = "welder_pass"
    lift_platform_license = "lift_platform_license"
    insurance = "insurance"
    tax_certificate = "tax_certificate"
    contract = "contract"
    werkvertrag = "werkvertrag"
    rahmenvertrag = "rahmenvertrag"
    nda = "nda"
    contract_amendment = "contract_amendment"
    equipmentliste = "equipmentliste"
    ehs_terms = "ehs_terms"
    agb_subcontractor = "agb_subcontractor"
    workpackage = "workpackage"
    purchase_order = "purchase_order"
    order_attachment = "order_attachment"
    contract_attachment = "contract_attachment"
    construction_plan = "construction_plan"
    subcontractor_invoice = "subcontractor_invoice"
    customer_timesheet = "customer_timesheet"
    subcontractor_timesheet = "subcontractor_timesheet"
    internal_timesheet = "internal_timesheet"
    stundenzettel = "stundenzettel"
    supplier_invoice = "supplier_invoice"
    ausgangsrechnung = "ausgangsrechnung"
    bank_statement = "bank_statement"
    mahnung = "mahnung"
    emailnewsletter = "emailnewsletter"
    emailcustomers = "emailcustomers"
    emailsuppliers = "emailsuppliers"
    emailcontractors = "emailcontractors"
    emailteam = "emailteam"
    email_stundenabrechnung = "email_stundenabrechnung"
    email_rechnungen = "email_rechnungen"
    email_bestellungen = "email_bestellungen"
    email_organisation = "email_organisation"
    invoice_attachment = "invoice_attachment"
    abwesenheitsnotiz = "abwesenheitsnotiz"
    su_scheine = "su_scheine"
    other_proof = "other_proof"
    other = "other"
    abnahmeprotokoll = "abnahmeprotokoll"
    projektdaten = "projektdaten"
    bilder = "bilder"
    audio_message = "audio_message"
    mp3 = "mp3"
    audinachricht = "audinachricht"


class DocumentStatus(str, enum.Enum):
    uploaded = "uploaded"
    assigned = "assigned"
    expired = "expired"
    invalid = "invalid"


class ReviewStatus(str, enum.Enum):
    imported = "imported"
    extracted = "extracted"
    classified = "classified"
    matched = "matched"
    ambiguous = "ambiguous"
    missing_context = "missing_context"
    validated = "validated"
    rejected = "rejected"


class BillingRunStatus(str, enum.Enum):
    draft = "draft"
    files_attached = "files_attached"
    imported = "imported"
    checked = "checked"
    review_required = "review_required"
    approved = "approved"
    invoice_generated = "invoice_generated"
    completed = "completed"


class MatchStatus(str, enum.Enum):
    matched = "matched"
    suggested = "suggested"
    ambiguous = "ambiguous"
    new_candidate = "new_candidate"
    missing_context = "missing_context"
    rejected = "rejected"
    validated = "validated"


class InvoiceClass(str, enum.Enum):
    subcontractor_invoice = "subcontractor_invoice"
    supplier_invoice = "supplier_invoice"
    unknown_invoice = "unknown_invoice"


class OwnerKind(str, enum.Enum):
    contractor = "contractor"
    customer = "customer"
    site = "site"
    supplier = "supplier"
    billing_run = "billing_run"
    none = "none"


class DocumentSource(str, enum.Enum):
    upload = "upload"
    email = "email"
    sharepoint = "sharepoint"
    csv_import = "csv_import"


class BillingFileRole(str, enum.Enum):
    customer_timesheet = "customer_timesheet"
    subcontractor_invoice = "subcontractor_invoice"
    subcontractor_timesheet = "subcontractor_timesheet"
    attachment = "attachment"


class BillingResultCode(str, enum.Enum):
    ok = "ok"
    diff = "diff"
    missing_customer = "missing_customer"
    missing_contractor = "missing_contractor"
    ambiguous = "ambiguous"


class ImportKind(str, enum.Enum):
    csv_customers = "csv_customers"
    csv_contractors = "csv_contractors"
    csv_sites = "csv_sites"
    csv_timesheet = "csv_timesheet"
    email = "email"
    sharepoint = "sharepoint"
    upload = "upload"


class ImportBatchStatus(str, enum.Enum):
    pending = "pending"
    previewing = "previewing"
    confirmed = "confirmed"
    rejected = "rejected"


class ReviewTaskKind(str, enum.Enum):
    new_contractor = "new_contractor"
    unclear_document = "unclear_document"
    missing_site = "missing_site"
    missing_license = "missing_license"
    hours_diff = "hours_diff"
    missing_subcontractor_invoice = "missing_subcontractor_invoice"
    missing_customer_hours = "missing_customer_hours"
    unknown_invoice = "unknown_invoice"


class ReviewTaskStatus(str, enum.Enum):
    open = "open"
    in_progress = "in_progress"
    done = "done"
    dismissed = "dismissed"


class AuditSource(str, enum.Enum):
    ui = "ui"
    import_ = "import"
    api = "api"
    job = "job"
