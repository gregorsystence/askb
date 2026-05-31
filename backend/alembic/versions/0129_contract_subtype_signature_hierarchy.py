"""0129 — Contract subtypes + signature/hierarchy + value fields (additive).

Adds the contract-family discriminator, signature lifecycle, party bucket,
contract value breakdown and self-referential hierarchy/supersede columns to
``documents_contracts``. Registers the contract subtypes as ``document_type_code``
enum values + ``document_types`` rows (all storing into ``documents_contracts``,
SU-Scheine principle). Purely additive; the existing ``contract`` doc type and
its storage flow stay intact. Full-text columns already exist (no text migration).
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0129_contract_subtype_signature_hierarchy"
down_revision: Union[str, Sequence[str], None] = "0128_order_fields_lines"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# (code, label_de) — all route to documents_contracts (umbrella "contracts").
_CONTRACT_SUBTYPE_CODES = [
    ("werkvertrag", "Werkvertrag"),
    ("rahmenvertrag", "Rahmenvertrag"),
    ("nda", "Geheimhaltungsvereinbarung (NDA)"),
    ("contract_amendment", "Vertragsnachtrag / Ergänzung"),
    ("equipmentliste", "Equipmentliste"),
    ("ehs_terms", "EHS-Bestimmungen"),
    ("agb_subcontractor", "Allgemeine Vertragsbedingungen Nachunternehmer"),
    ("workpackage", "Workpackage"),
]
_ALLOWED_KINDS = ["kunde", "kundenkontakt", "subunternehmer", "subunternehmerkontakt", "mandant"]


def upgrade() -> None:
    conn = op.get_bind()

    op.add_column("documents_contracts", sa.Column("contract_subtype", sa.String(length=32), nullable=True))
    op.add_column("documents_contracts", sa.Column("project_number", sa.String(length=128), nullable=True))
    op.add_column("documents_contracts", sa.Column("signature_status", sa.String(length=16), nullable=True))
    op.add_column("documents_contracts", sa.Column("signature_source", sa.String(length=32), nullable=True))
    op.add_column("documents_contracts", sa.Column("party_bucket", sa.String(length=16), nullable=True))
    op.add_column("documents_contracts", sa.Column("value_net_euro", sa.Numeric(12, 2), nullable=True))
    op.add_column("documents_contracts", sa.Column("value_vat_percent", sa.Numeric(5, 2), nullable=True))
    op.add_column("documents_contracts", sa.Column("value_vat_euro", sa.Numeric(12, 2), nullable=True))
    op.add_column("documents_contracts", sa.Column("value_gross_euro", sa.Numeric(12, 2), nullable=True))
    op.add_column(
        "documents_contracts",
        sa.Column(
            "parent_contract_id",
            sa.dialects.postgresql.UUID(as_uuid=True),
            sa.ForeignKey("documents_contracts.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "documents_contracts",
        sa.Column(
            "superseded_by_id",
            sa.dialects.postgresql.UUID(as_uuid=True),
            sa.ForeignKey("documents_contracts.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "documents_contracts",
        sa.Column("is_superseded", sa.Boolean(), nullable=False, server_default="false"),
    )
    op.add_column("documents_contracts", sa.Column("superseded_at", sa.TIMESTAMP(timezone=True), nullable=True))

    op.create_index("ix_documents_contracts_contract_subtype", "documents_contracts", ["contract_subtype"], unique=False)
    op.create_index("ix_documents_contracts_project_number", "documents_contracts", ["project_number"], unique=False)
    op.create_index("ix_documents_contracts_signature_status", "documents_contracts", ["signature_status"], unique=False)
    op.create_index("ix_documents_contracts_party_bucket", "documents_contracts", ["party_bucket"], unique=False)
    op.create_index("ix_documents_contracts_parent_contract_id", "documents_contracts", ["parent_contract_id"], unique=False)
    op.create_index("ix_documents_contracts_superseded_by_id", "documents_contracts", ["superseded_by_id"], unique=False)

    # Enum ADD VALUE must run outside a transaction block.
    with op.get_context().autocommit_block():
        for code, _ in _CONTRACT_SUBTYPE_CODES:
            conn.execute(sa.text(f"ALTER TYPE document_type_code ADD VALUE IF NOT EXISTS '{code}'"))

    for code, label_de in _CONTRACT_SUBTYPE_CODES:
        conn.execute(
            sa.text(
                """
                INSERT INTO document_types
                    (id, code, label_de, file_format, storage_data_table, storage_target_table,
                     allowed_entity_kinds, has_expiry, is_mandatory_default, created_at, updated_at)
                SELECT gen_random_uuid(), :code, :label_de, 'PDF', 'documents_contracts', 'documents_contracts',
                       :kinds, false, false, now(), now()
                WHERE NOT EXISTS (
                    SELECT 1 FROM document_types WHERE code = :code AND deleted_at IS NULL
                )
                """
            ),
            {"code": code, "label_de": label_de, "kinds": _ALLOWED_KINDS},
        )


def downgrade() -> None:
    conn = op.get_bind()
    for code, _ in _CONTRACT_SUBTYPE_CODES:
        conn.execute(
            sa.text("UPDATE document_types SET deleted_at = now() WHERE code = :code AND deleted_at IS NULL"),
            {"code": code},
        )
    op.drop_index("ix_documents_contracts_superseded_by_id", table_name="documents_contracts")
    op.drop_index("ix_documents_contracts_parent_contract_id", table_name="documents_contracts")
    op.drop_index("ix_documents_contracts_party_bucket", table_name="documents_contracts")
    op.drop_index("ix_documents_contracts_signature_status", table_name="documents_contracts")
    op.drop_index("ix_documents_contracts_project_number", table_name="documents_contracts")
    op.drop_index("ix_documents_contracts_contract_subtype", table_name="documents_contracts")
    op.drop_column("documents_contracts", "superseded_at")
    op.drop_column("documents_contracts", "is_superseded")
    op.drop_column("documents_contracts", "superseded_by_id")
    op.drop_column("documents_contracts", "parent_contract_id")
    op.drop_column("documents_contracts", "value_gross_euro")
    op.drop_column("documents_contracts", "value_vat_euro")
    op.drop_column("documents_contracts", "value_vat_percent")
    op.drop_column("documents_contracts", "value_net_euro")
    op.drop_column("documents_contracts", "party_bucket")
    op.drop_column("documents_contracts", "signature_source")
    op.drop_column("documents_contracts", "signature_status")
    op.drop_column("documents_contracts", "project_number")
    op.drop_column("documents_contracts", "contract_subtype")
