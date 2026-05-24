"""document_storage_paths — central registry for local + SharePoint storage locations.

Revision ID: 0092_document_storage_paths
Revises: 0091_drop_mandant_banken
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0092_document_storage_paths"
down_revision: Union[str, Sequence[str], None] = "0091_drop_mandant_banken"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_SP_IMPORT = (
    "https://anlagenservicekaibischoff.sharepoint.com/:f:/s/"
    "AnlagenserviceKaiBischoff2/IgA0PMUhk6f9SK7gVBuqMILAAZa_QqC4uAuPGx43M3-urD0?e=3fhqUl"
)
_SP_INVOICE = (
    "https://anlagenservicekaibischoff.sharepoint.com/:f:/s/"
    "AnlagenserviceKaiBischoff2/IgCtnXEI7oEIS7v5d-IGCzlSAXI6Z9JYEwvHGw4InWM0am8?e=Uq2pPR"
)
_SP_ORDER_CUSTOMER = (
    "https://anlagenservicekaibischoff.sharepoint.com/:f:/s/"
    "AnlagenserviceKaiBischoff2/IgB-TzRYehKlSLWo8Rx40TIHAXKx3_62Rd3tVswIoOheg8E?e=pW8y8N"
)
_SP_ORDER_SU = (
    "https://anlagenservicekaibischoff.sharepoint.com/:f:/s/"
    "AnlagenserviceKaiBischoff2/IgA0PMUhk6f9SK7gVBuqMILAAZa_QqC4uAuPGx43M3-urD0?e=qsBV0A"
)
_SP_BANK = (
    "https://anlagenservicekaibischoff.sharepoint.com/:f:/s/"
    "AnlagenserviceKaiBischoff2/IgCdsDnLtKI5T7SMb2GuWz39AVer8r59MRDZ79RltO-DLSQ?e=yMnMhR"
)

_SEEDS: list[tuple[str, str | None, str, str | None]] = [
    ("raw_email", None, "{datastore}/raw/email/", None),
    ("contractors_root", None, "{contractors_root}/", None),
    ("rechnungseingang_root", None, "{datastore}/rechnungseingang/", None),
    ("committed_documents_base", None, "{datastore}/committed/documents/", None),
    (
        "committed_documents",
        None,
        "{datastore}/committed/documents/{owner_kind}/{owner_ref}/{doc_type}/{year}/",
        None,
    ),
    ("rechnungseingang_lieferant", "supplier_invoice", "{datastore}/rechnungseingang/lieferant/", _SP_INVOICE),
    (
        "rechnungseingang_subunternehmer",
        "subcontractor_invoice",
        "{datastore}/rechnungseingang/subunternehmer/",
        _SP_INVOICE,
    ),
    ("rechnungseingang_wrong", "subcontractor_invoice", "{datastore}/rechnungseingang/wrong/", _SP_INVOICE),
    ("bestellungen_kunde", "purchase_order", "{datastore}/bestellungen/kunde/", _SP_ORDER_CUSTOMER),
    ("bestellungen_subunternehmer", "purchase_order", "{datastore}/bestellungen/subunternehmer/", _SP_ORDER_SU),
    ("kontoauszuege_mandant", "bank_statement", "{datastore}/kontoauszuege/mandant/", _SP_BANK),
    ("vertraege_kunde", "contract", "{datastore}/vertraege/kunde/", None),
    ("bestellungen_anhaenge", "order_attachment", "{datastore}/bestellungen/{bucket}/anhaenge/", None),
    ("vertraege_anhaenge", "contract_attachment", "{datastore}/vertraege/kunde/anhaenge/", None),
    ("baustellenplaene_kunde", "construction_plan", "{datastore}/baustellenplaene/kunde/", None),
    ("stundenzettel_kunde", "customer_timesheet", "{datastore}/stundenzettel/kunde/", None),
    ("stundenzettel_subunternehmer", "subcontractor_timesheet", "{datastore}/stundenzettel/subunternehmer/", None),
    ("sharepoint_import_default", None, "", _SP_IMPORT),
    ("sharepoint_invoice_archive", None, "", _SP_INVOICE),
    ("sharepoint_order_customer", None, "", _SP_ORDER_CUSTOMER),
    ("sharepoint_order_subcontractor", None, "", _SP_ORDER_SU),
    ("sharepoint_bank_statement", None, "", _SP_BANK),
]


def upgrade() -> None:
    op.create_table(
        "document_storage_paths",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("ort", sa.String(length=64), nullable=False),
        sa.Column("document_type", sa.String(length=64), nullable=True),
        sa.Column("local_path", sa.Text(), nullable=False),
        sa.Column("sharepoint_url", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("ort", name="uq_document_storage_paths_ort"),
    )
    op.create_index("ix_document_storage_paths_document_type", "document_storage_paths", ["document_type"])

    conn = op.get_bind()
    for ort, document_type, local_path, sharepoint_url in _SEEDS:
        conn.execute(
            sa.text(
                """
                INSERT INTO document_storage_paths (ort, document_type, local_path, sharepoint_url)
                VALUES (:ort, :document_type, :local_path, :sharepoint_url)
                ON CONFLICT (ort) DO NOTHING
                """
            ),
            {
                "ort": ort,
                "document_type": document_type,
                "local_path": local_path,
                "sharepoint_url": sharepoint_url,
            },
        )

    # Migrate legacy storage_paths rows (logical_name -> ort) when not already seeded.
    conn.execute(
        sa.text(
            """
            INSERT INTO document_storage_paths (ort, document_type, local_path, sharepoint_url)
            SELECT
                sp.logical_name,
                sp.document_type_code,
                sp.local_path_template,
                sp.sharepoint_url
            FROM storage_paths sp
            WHERE sp.logical_name IS NOT NULL
              AND NOT EXISTS (
                SELECT 1 FROM document_storage_paths dsp WHERE dsp.ort = sp.logical_name
              )
            """
        )
    )


def downgrade() -> None:
    op.drop_index("ix_document_storage_paths_document_type", table_name="document_storage_paths")
    op.drop_table("document_storage_paths")
