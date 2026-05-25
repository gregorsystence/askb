"""Order SU schema fields + buzzwords in document_value_buzzwords."""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0099_order_subunternehmer"
down_revision: Union[str, Sequence[str], None] = "0098_contract_rahmenvertrag_buzzwords"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# H1 — Doc-Type purchase_order
_H1_PURCHASE_ORDER = [
    ("doc_type_purchase_order", "bestellung", 100),
    ("doc_type_purchase_order", "lieferanschrift", 98),
    ("doc_type_purchase_order", "rechnungsanschrift", 98),
    ("doc_type_purchase_order", "leistungszeitraum", 97),
    ("doc_type_purchase_order", "leistungsbeschreibung", 90),
    ("doc_type_purchase_order", "bestellbetrag", 85),
    ("doc_type_purchase_order", "netto", 85),
    ("doc_type_purchase_order", "rahmenwerkvertrag für subunternehmerleistungen", 88),
    ("doc_type_purchase_order", "rahmenwerkvertrag fur subunternehmerleistungen", 88),
    ("doc_type_purchase_order", "auftragsbestätigungen", 80),
    ("doc_type_purchase_order", "auftragsbestaetigungen", 80),
    ("doc_type_purchase_order", "askb anlagenservice", 75),
    ("doc_type_purchase_order", "heidestr", 70),
    ("doc_type_purchase_order", "06901 kemberg", 70),
]

_H1_REQUIRED_PURCHASE_ORDER = [
    ("doc_type_required_purchase_order", "bestellung", 510),
    ("doc_type_required_purchase_order", "lieferanschrift", 508),
    ("doc_type_required_purchase_order", "rechnungsanschrift", 507),
    ("doc_type_required_purchase_order", "leistungszeitraum", 506),
    ("doc_type_required_purchase_order", "bestellnummer", 505),
]

# H2 — Feldextraktion order_bool
_H2_ORDER_FIELDS = [
    ("order_number", "bestellnummer", 100),
    ("order_number", r"DE\d{2}-\d{3}-\d{3}", 340),
    ("order_date", "datum", 100),
    ("order_contract_number", "vertragsnummer", 100),
    ("order_service_period", "leistungszeitraum", 100),
    ("order_delivery_section", "lieferanschrift", 100),
    ("order_billing_section", "rechnungsanschrift", 100),
    ("order_auftragnehmer", "auftragnehmer", 90),
    ("order_auftragnehmer", "unterschrift auftragnehmer", 90),
    ("order_su_header", "bestellung", 85),
    ("order_mandant", "askb anlagenservice", 100),
    ("order_mandant", "steuernummer", 95),
    ("order_su_signal", "subunternehmer", 80),
    ("order_su_signal", "auftragnehmer", 78),
]

_REGEX_FIELD_KEYS = {"order_number"}


def _insert_buzzwords(conn) -> None:
    for field_key, pattern, priority in _H1_PURCHASE_ORDER + _H1_REQUIRED_PURCHASE_ORDER + _H2_ORDER_FIELDS:
        is_regex = field_key in _REGEX_FIELD_KEYS
        conn.execute(
            sa.text(
                """
                INSERT INTO document_value_buzzwords
                    (id, field_key, locale, pattern, priority, is_regex, is_active, created_at, updated_at)
                SELECT gen_random_uuid(), CAST(:field_key AS varchar), 'de', :pattern, :priority, :is_regex, true, now(), now()
                WHERE NOT EXISTS (
                    SELECT 1 FROM document_value_buzzwords
                    WHERE field_key = CAST(:field_key AS varchar)
                      AND lower(pattern) = lower(:pattern)
                      AND deleted_at IS NULL
                )
                """
            ),
            {
                "field_key": field_key,
                "pattern": pattern,
                "priority": priority,
                "is_regex": is_regex,
            },
        )


def upgrade() -> None:
    op.add_column("documents_orders", sa.Column("contract_number", sa.String(length=128), nullable=True))
    op.add_column("documents_orders", sa.Column("service_period_start", sa.Date(), nullable=True))
    op.add_column("documents_orders", sa.Column("service_period_end", sa.Date(), nullable=True))
    op.add_column(
        "documents_orders",
        sa.Column(
            "construction_site_id",
            sa.dialects.postgresql.UUID(as_uuid=True),
            sa.ForeignKey("construction_sites.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.create_index("ix_documents_orders_construction_site_id", "documents_orders", ["construction_site_id"])
    op.create_index("ix_documents_orders_contract_number", "documents_orders", ["contract_number"])
    conn = op.get_bind()
    _insert_buzzwords(conn)
    conn.execute(
        sa.text(
            "UPDATE document_value_buzzwords SET is_regex = false "
            "WHERE field_key = 'order_number' AND lower(pattern) = 'bestellnummer' AND deleted_at IS NULL"
        )
    )


def downgrade() -> None:
    conn = op.get_bind()
    all_rows = _H1_PURCHASE_ORDER + _H1_REQUIRED_PURCHASE_ORDER + _H2_ORDER_FIELDS
    for field_key, pattern, _priority in all_rows:
        conn.execute(
            sa.text(
                "UPDATE document_value_buzzwords SET deleted_at = now() "
                "WHERE field_key = :field_key AND lower(pattern) = lower(:pattern) AND deleted_at IS NULL"
            ),
            {"field_key": field_key, "pattern": pattern},
        )
    op.drop_index("ix_documents_orders_contract_number", table_name="documents_orders")
    op.drop_index("ix_documents_orders_construction_site_id", table_name="documents_orders")
    op.drop_column("documents_orders", "construction_site_id")
    op.drop_column("documents_orders", "service_period_end")
    op.drop_column("documents_orders", "service_period_start")
    op.drop_column("documents_orders", "contract_number")
