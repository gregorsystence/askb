"""Form submit orchestration — Step 7 batch + commit bundle."""
from __future__ import annotations

import re
import unicodedata
import uuid
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.forms.master_data_batch import run_step7_for_stage_item as _run_step7
from app.forms.types import FormContext, SubmitPlan
from app.models.banking_account import BankingAccount
from app.services.address_validation import (
    is_plausible_city,
    is_plausible_country,
    is_plausible_house_number,
    is_plausible_postal_code,
    is_plausible_street,
)
from app.models.contractor import Contractor
from app.models.contractor_contact import ContractorContact
from app.models.customer import Customer
from app.models.customer_contact import CustomerContact
from app.models.other_contact import OtherContact
from app.models.supplier import Supplier
from app.models.supplier_contact import SupplierContact


def _normalize_company_name(value: str) -> str:
    s = unicodedata.normalize("NFKD", value or "")
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = re.sub(r"[^a-zA-Z0-9]+", "_", s.strip().lower())
    return s.strip("_")


def _trim(value: Any) -> str | None:
    text = str(value or "").strip()
    return text or None


def _handle_banking_account_upsert(db: Session, payload: dict[str, Any]) -> dict[str, Any]:
    from app.services.banking_account_service import BankingAccountIncompleteError, create_banking_account_enriched

    fields = dict(payload.get("fields") or {})
    try:
        row = create_banking_account_enriched(
            db,
            owner_kind=str(fields.get("owner_kind") or "").strip().lower(),
            owner_id=UUID(str(fields["owner_id"])),
            iban=fields.get("iban"),
            account_holder_name=fields.get("account_holder_name"),
            bic_hint=fields.get("bic"),
            bankname_hint=fields.get("bankname"),
            blz_hint=fields.get("blz"),
            allow_incomplete=True,
            is_active=True,
        )
    except BankingAccountIncompleteError as exc:
        return {"status": "failed", "reason": str(exc)}
    except ValueError as exc:
        return {"status": "failed", "reason": str(exc)}
    return {"status": "ok", "banking_account_id": str(row.id)}


def _handle_entity_address_upsert(db: Session, payload: dict[str, Any]) -> dict[str, Any]:
    """Fill a matched entity's address columns (only empty ones) from the document form."""
    fields = dict(payload.get("fields") or {})
    owner_kind = str(fields.get("owner_kind") or "").strip().lower()
    try:
        owner_id = UUID(str(fields["owner_id"]))
    except (KeyError, ValueError):
        return {"status": "failed", "reason": "owner_id_invalid"}

    # (model, column-prefix). Contractor uses contractor_* columns; the firm entities
    # use bare street/house_number/... columns.
    if owner_kind == "subunternehmer":
        row = db.get(Contractor, owner_id)
        prefix = "contractor_"
    elif owner_kind == "lieferant":
        row = db.get(Supplier, owner_id)
        prefix = ""
    elif owner_kind == "kunde":
        row = db.get(Customer, owner_id)
        prefix = ""
    elif owner_kind == "mandant":
        from app.models.mandant import Mandant

        row = db.get(Mandant, owner_id)
        prefix = ""
    else:
        return {"status": "failed", "reason": f"unsupported_owner_kind:{owner_kind}"}

    if row is None or getattr(row, "deleted_at", None) is not None:
        return {"status": "failed", "reason": "entity_not_found"}

    _PLAUSIBILITY_GUARDS = {
        "street": is_plausible_street,
        "house_number": is_plausible_house_number,
        "postal_code": is_plausible_postal_code,
        "city": is_plausible_city,
        "country": is_plausible_country,
    }

    updated: list[str] = []
    skipped: list[str] = []
    for key in ("street", "house_number", "postal_code", "city", "country"):
        value = _trim(fields.get(key))
        if not value:
            continue
        guard = _PLAUSIBILITY_GUARDS.get(key)
        if guard and not guard(value):
            skipped.append(f"{key}:implausible")
            continue
        column = f"{prefix}{key}"
        if not hasattr(row, column):
            continue
        # Fill only empty target columns (additive enrichment, never overwrite master).
        if not _trim(getattr(row, column, None)):
            setattr(row, column, value)
            updated.append(column)
    db.flush()
    return {
        "status": "ok",
        "owner_kind": owner_kind,
        "entity_id": str(owner_id),
        "updated": updated,
        "skipped": skipped,
    }


def _handle_contact_data_upsert(db: Session, payload: dict[str, Any]) -> dict[str, Any]:
    fields = dict(payload.get("fields") or {})
    owner_kind = str(fields.get("owner_kind") or "").strip().lower()
    owner_id = UUID(str(fields["owner_id"]))
    first_name = _trim(fields.get("firstname"))
    last_name = _trim(fields.get("lastname")) or "Unbekannt"
    email = _trim(fields.get("email"))
    phone = _trim(fields.get("phone"))
    if owner_kind == "kunde":
        row = CustomerContact(
            customer_id=owner_id,
            first_name=first_name,
            last_name=last_name,
            email=email,
            phone=phone,
            active=True,
        )
    elif owner_kind == "lieferant":
        row = SupplierContact(
            supplier_id=owner_id,
            first_name=first_name,
            last_name=last_name,
            email=email,
            phone=phone,
            active=True,
        )
    elif owner_kind == "subunternehmer":
        row = ContractorContact(
            contractor_id=owner_id,
            first_name=first_name,
            last_name=last_name,
            email=email,
            phone=phone,
            active=True,
        )
    else:
        return {"status": "failed", "reason": f"unsupported_owner_kind:{owner_kind}"}
    db.add(row)
    db.flush()
    return {"status": "ok", "contact_id": str(row.id), "owner_kind": owner_kind}


def _handle_entity_from_mail_upsert(db: Session, payload: dict[str, Any]) -> dict[str, Any]:
    fields = dict(payload.get("fields") or {})
    entity_kind = str(fields.get("entity_kind") or "").strip().lower()
    email = _trim(fields.get("email"))
    if not email:
        return {"status": "failed", "reason": "email_required"}
    company_name = _trim(fields.get("company_name")) or email.split("@", 1)[0]
    first_name = _trim(fields.get("contact_firstname"))
    last_name = _trim(fields.get("contact_lastname"))
    phone = _trim(fields.get("phone"))
    street = _trim(fields.get("street"))
    postal_code = _trim(fields.get("postal_code"))
    city = _trim(fields.get("city"))
    contact_label = " ".join(x for x in [first_name, last_name] if x).strip() or None

    if entity_kind == "other":
        row = OtherContact(
            id=uuid.uuid4(),
            email=email.lower(),
            firma=company_name,
            contact_label=contact_label,
            entity_kind_hint="other",
            contact_match_kind="manual",
            source="mail_stage",
            active=True,
        )
        db.add(row)
        db.flush()
        return {"status": "ok", "entity_kind": "other_contact", "entity_id": str(row.id)}

    if entity_kind == "kunde":
        customer = Customer(
            company_name=company_name,
            company_name_normalized=_normalize_company_name(company_name)[:255],
            street=street,
            postal_code=postal_code,
            city=city,
            customer_email=email,
            customer_phone=phone,
        )
        db.add(customer)
        db.flush()
        contact_id = None
        if first_name or last_name:
            contact = CustomerContact(
                customer_id=customer.id,
                first_name=first_name,
                last_name=last_name or "Unbekannt",
                email=email,
                phone=phone,
                active=True,
            )
            db.add(contact)
            db.flush()
            contact_id = str(contact.id)
        return {
            "status": "ok",
            "entity_kind": "kunde",
            "entity_id": str(customer.id),
            "contact_id": contact_id,
        }

    if entity_kind == "lieferant":
        supplier = Supplier(
            name=company_name,
            name_normalized=_normalize_company_name(company_name)[:255],
            email=email,
            phone=phone,
            street=street,
            postal_code=postal_code,
            city=city,
        )
        db.add(supplier)
        db.flush()
        contact_id = None
        if first_name or last_name:
            contact = SupplierContact(
                supplier_id=supplier.id,
                first_name=first_name,
                last_name=last_name or "Unbekannt",
                email=email,
                phone=phone,
                active=True,
            )
            db.add(contact)
            db.flush()
            contact_id = str(contact.id)
        return {
            "status": "ok",
            "entity_kind": "lieferant",
            "entity_id": str(supplier.id),
            "contact_id": contact_id,
        }

    if entity_kind == "subunternehmer":
        contractor = Contractor(
            contractor_name=last_name or company_name,
            contractor_first_name=first_name,
            contractor_name_normalized=_normalize_company_name(f"{last_name or company_name}_{first_name or ''}")[:255],
            contractor_company=company_name,
            contractor_email=email,
            contractor_phone=phone,
            contractor_street=street,
            contractor_postal_code=postal_code,
            contractor_city=city,
            contractor_active=True,
        )
        db.add(contractor)
        db.flush()
        contact_id = None
        if first_name or last_name:
            contact = ContractorContact(
                contractor_id=contractor.id,
                first_name=first_name,
                last_name=last_name or contractor.contractor_name,
                email=email,
                phone=phone,
                active=True,
            )
            db.add(contact)
            db.flush()
            contact_id = str(contact.id)
        return {
            "status": "ok",
            "entity_kind": "subunternehmer",
            "entity_id": str(contractor.id),
            "contact_id": contact_id,
        }

    return {"status": "failed", "reason": f"unsupported_entity_kind:{entity_kind}"}


def _handle_other_contact_upsert(db: Session, payload: dict[str, Any]) -> dict[str, Any]:
    fields = dict(payload.get("fields") or {})
    email = _trim(fields.get("email"))
    if not email:
        return {"status": "failed", "reason": "email_required"}
    first_name = _trim(fields.get("contact_firstname"))
    last_name = _trim(fields.get("contact_lastname"))
    contact_label = " ".join(x for x in [first_name, last_name] if x).strip() or None
    row = OtherContact(
        id=uuid.uuid4(),
        email=email.lower(),
        firma=_trim(fields.get("firma")),
        contact_label=contact_label,
        entity_kind_hint="other_contact",
        contact_match_kind="manual",
        source="mail_stage",
        notes=_trim(fields.get("notes")),
        active=True,
    )
    db.add(row)
    db.flush()
    return {"status": "ok", "entity_kind": "other_contact", "entity_id": str(row.id)}


_COMMIT_HANDLERS = {
    "banking_account_upsert": _handle_banking_account_upsert,
    "entity_address_upsert": _handle_entity_address_upsert,
    "contact_data_upsert": _handle_contact_data_upsert,
    "entity_from_mail_upsert": _handle_entity_from_mail_upsert,
    "other_contact_upsert": _handle_other_contact_upsert,
}


def execute_submit_plan(db: Session, *, plan: SubmitPlan, context: FormContext) -> dict[str, Any]:
    results: list[dict[str, Any]] = []
    for step in plan.steps:
        handler = _COMMIT_HANDLERS.get(step.handler)
        if handler is None:
            results.append({"handler": step.handler, "status": "skipped", "reason": "unknown_handler"})
            continue
        results.append({"handler": step.handler, **handler(db, step.payload)})
    db.commit()
    return {"status": "ok", "form_code": plan.form_code, "scope": context.scope, "steps": results}


def _pending_enrichments(item: Any) -> list[dict[str, Any]]:
    reasons = dict(getattr(item, "matching_reasons", None) or {})
    return [
        e for e in (reasons.get("prepared_enrichments") or [])
        if str(e.get("status") or "") == "pending_review"
    ]


def execute_commit_bundle(
    db: Session,
    *,
    item_id: str,
    attachment_ids: list[str] | None = None,
    enrichments_approved: bool = True,
) -> dict[str, Any]:
    """Enrichment approved → commit_for_doctype via _commit_stage_item_strict (B3-14)."""
    from uuid import UUID

    from app.models.mail_stage import MailStageItem
    from app.services.email_stage import (
        _auto_merge_committed_invoice_documents_for_stage_item,
        _commit_stage_item_strict,
    )

    del attachment_ids
    item = db.get(MailStageItem, UUID(item_id))
    if item is None:
        return {
            "status": "failed",
            "reason": "Stage item not found",
            "item_id": item_id,
        }
    # Optional master-data enrichments (e.g. add_account_data) are advisory and must NOT
    # hard-block the commit. They are applied via their own dedicated inline form
    # (formsApi.submit) when the user chooses to. Here we only surface that some remain
    # unapplied, never block. (Decision: form + non-blocking.)
    pending = _pending_enrichments(item)
    skipped_enrichments = pending if (pending and not enrichments_approved) else []
    try:
        stage_item_id = item.id
        commit_result = _commit_stage_item_strict(db, item=item)
        db.commit()
        try:
            _auto_merge_committed_invoice_documents_for_stage_item(db, stage_item_id=stage_item_id)
            db.commit()
        except Exception:
            db.rollback()
        out = {"status": "ok", "item_id": item_id, "result": commit_result}
        if skipped_enrichments:
            out["skipped_enrichments"] = [
                str(e.get("form_code") or e.get("kind") or "enrichment") for e in skipped_enrichments
            ]
        return out
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        return {"status": "failed", "reason": str(exc)[:400], "item_id": item_id}


def execute_commit_batch(
    db: Session,
    *,
    item_ids: list[str],
    enrichments_approved_by_item: dict[str, bool] | None = None,
) -> dict[str, Any]:
    """Batch wrapper — commit_batch route delegates here (B3-14)."""
    from app.models.mail_stage import MailStageItem

    approved_map = enrichments_approved_by_item or {}
    item_results: list[dict[str, Any]] = []
    total_processed = 0
    total_failed = 0
    for raw_id in item_ids:
        approved = approved_map.get(str(raw_id), True)
        out = execute_commit_bundle(db, item_id=str(raw_id), enrichments_approved=approved)
        if out.get("status") == "ok":
            total_processed += 1
            result = out.get("result") or {}
            item_results.append(
                {
                    "stage_item_id": str(raw_id),
                    "status": str(result.get("status") or "committed"),
                    "message": result.get("message"),
                    "existing_invoice_id": result.get("existing_invoice_id"),
                }
            )
        else:
            total_failed += 1
            item_results.append(
                {
                    "stage_item_id": str(raw_id),
                    "status": "failed",
                    "message": str(out.get("reason") or out.get("status") or "commit_failed"),
                    "existing_invoice_id": None,
                }
            )
    remaining = (
        db.execute(
            select(func.count()).select_from(MailStageItem).where(
                MailStageItem.deleted_at.is_(None),
                MailStageItem.processing_state == "staged",
            )
        ).scalar_one()
        or 0
    )
    return {
        "total_requested": len(item_ids),
        "total_processed": total_processed,
        "total_failed": total_failed,
        "remaining": int(remaining),
        "item_results": item_results,
        "chunks": [],
    }


def run_step7_for_stage_item(db: Session, *, item_id: str) -> dict[str, Any]:
    return _run_step7(db, item_id=UUID(item_id))
