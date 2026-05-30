"""Contractor CRUD and OCR helpers."""
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.db import get_db
from app.models.contractor import Contractor
from app.models.document import Document
from app.models.import_batch import ImportItem
from app.models.user import User
from app.schemas.contractor import (
    ContractorCreate,
    ContractorDerivedApplyRequest,
    ContractorListItem,
    ContractorOcrSuggestions,
    ContractorRead,
    ContractorUpdate,
)


router = APIRouter(prefix="/contractors", tags=["contractors"])


def _ascii_fold(value: str) -> str:
    s = unicodedata.normalize("NFKD", value or "")
    return "".join(ch for ch in s if not unicodedata.combining(ch))


def _normalize_contractor_name(name: str, first_name: str | None) -> str:
    parts = [p for p in [name, first_name or ""] if p]
    raw = " ".join(parts)
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "_", _ascii_fold(raw).strip().lower())
    return cleaned.strip("_")


def _apply_text(contractor: Contractor, attr: str, value: str | None, *, overwrite: bool, max_len: int | None = None) -> None:
    if value is None:
        return
    v = value.strip()
    if not v:
        return
    if max_len:
        v = v[:max_len]
    current = getattr(contractor, attr)
    if overwrite or not current:
        setattr(contractor, attr, v)


@router.get("", response_model=list[ContractorListItem])
def list_contractors(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[ContractorListItem]:
    rows = db.execute(
        select(Contractor)
        .where(Contractor.deleted_at.is_(None))
        .order_by(Contractor.contractor_active.desc(), Contractor.contractor_name_normalized.asc())
    ).scalars().all()
    return [ContractorListItem.model_validate(r) for r in rows]


@router.post("", response_model=ContractorRead, status_code=201)
def create_contractor(
    payload: ContractorCreate,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> ContractorRead:
    name = payload.contractor_name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="contractor_name required")
    first = (payload.contractor_first_name or "").strip() or None
    normalized = _normalize_contractor_name(name, first)
    if not normalized:
        raise HTTPException(status_code=400, detail="contractor_name not normalizable")
    row = Contractor(
        contractor_name=name[:255],
        contractor_first_name=first[:255] if first else None,
        contractor_name_normalized=normalized[:255],
        contractor_company=(payload.contractor_company or "").strip()[:255] or None,
        contractor_email=(payload.contractor_email or "").strip().lower() or None,
        contractor_email_alt_1=(payload.contractor_email_alt_1 or "").strip().lower() or None,
        contractor_email_alt_2=(payload.contractor_email_alt_2 or "").strip().lower() or None,
        contractor_phone=(payload.contractor_phone or "").strip() or None,
        contractor_active=bool(payload.contractor_active),
    )
    # Persist the full address / contract / tax payload the UI sends (previously dropped).
    _apply_text(row, "contractor_street", payload.contractor_street, overwrite=True, max_len=4000)
    _apply_text(row, "contractor_house_number", payload.contractor_house_number, overwrite=True, max_len=32)
    _apply_text(row, "contractor_postal_code", payload.contractor_postal_code, overwrite=True, max_len=32)
    _apply_text(row, "contractor_city", payload.contractor_city, overwrite=True, max_len=128)
    _apply_text(row, "contractor_country", payload.contractor_country, overwrite=True, max_len=128)
    _apply_text(row, "contractor_area", payload.contractor_area, overwrite=True, max_len=4000)
    _apply_text(row, "contractor_notes", payload.contractor_notes, overwrite=True, max_len=20000)
    _apply_text(row, "contractor_contract_nr_germany", payload.contractor_contract_nr_germany, overwrite=True, max_len=64)
    _apply_text(row, "contractor_contract_nr_poland", payload.contractor_contract_nr_poland, overwrite=True, max_len=64)
    _apply_text(row, "contractor_tax_id_pl_nip", payload.contractor_tax_id_pl_nip, overwrite=True, max_len=32)
    if payload.contractor_default_hourly_rate is not None:
        row.contractor_default_hourly_rate = payload.contractor_default_hourly_rate
    if payload.contractor_sstart is not None:
        row.contractor_sstart = payload.contractor_sstart
    db.add(row)
    db.commit()
    db.refresh(row)
    try:
        from app.services.contractor_sharepoint_folders import ensure_contractor_sharepoint_folder

        ensure_contractor_sharepoint_folder(row)
    except Exception:
        pass
    return ContractorRead.model_validate(row)


@router.get("/{contractor_id}", response_model=ContractorRead)
def get_contractor(
    contractor_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> ContractorRead:
    row = db.get(Contractor, contractor_id)
    if not row or row.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Contractor not found")
    return ContractorRead.model_validate(row)


@router.put("/{contractor_id}", response_model=ContractorRead)
def update_contractor(
    contractor_id: UUID,
    payload: ContractorUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> ContractorRead:
    row = db.get(Contractor, contractor_id)
    if not row or row.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Contractor not found")
    data = payload.model_dump(exclude_unset=True)
    email_keys = {"contractor_email", "contractor_email_alt_1", "contractor_email_alt_2"}
    text_keys = {
        "contractor_name": 255,
        "contractor_first_name": 255,
        "contractor_company": 255,
        "contractor_email": 255,
        "contractor_email_alt_1": 255,
        "contractor_email_alt_2": 255,
        "contractor_phone": 64,
        "contractor_house_number": 32,
        "contractor_postal_code": 32,
        "contractor_city": 128,
        "contractor_country": 128,
        "contractor_contract_nr_germany": 64,
        "contractor_contract_nr_poland": 64,
        "contractor_tax_id_pl_nip": 32,
    }
    for key, value in data.items():
        if key in text_keys:
            if value is None:
                setattr(row, key, None)
            else:
                v = str(value).strip()
                if key in email_keys:
                    v = v.lower()
                if key == "contractor_tax_id_pl_nip":
                    v = re.sub(r"[\s\-]+", "", v)
                setattr(row, key, v[: text_keys[key]] if v else None)
        elif key in {"contractor_street", "contractor_area", "contractor_notes"}:
            setattr(row, key, str(value).strip() if value else None)
        elif key == "contractor_active" and value is not None:
            row.contractor_active = bool(value)
        elif key == "contractor_default_hourly_rate":
            row.contractor_default_hourly_rate = value
        elif key == "contractor_sstart":
            row.contractor_sstart = value
    row.contractor_name_normalized = _normalize_contractor_name(
        row.contractor_name,
        row.contractor_first_name,
    )[:255]
    db.commit()
    db.refresh(row)
    if {"contractor_name", "contractor_first_name"} & set(data.keys()):
        try:
            from app.services.contractor_sharepoint_folders import (
                ensure_contractor_sharepoint_folder,
                upload_pending_contractor_scheine,
            )

            ensure_contractor_sharepoint_folder(row)
            upload_pending_contractor_scheine(db, row)
            db.commit()
        except Exception:  # noqa: BLE001
            pass
    return ContractorRead.model_validate(row)


@router.patch("/{contractor_id}", response_model=ContractorListItem)
def patch_contractor_derived(
    contractor_id: UUID,
    payload: ContractorDerivedApplyRequest,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> ContractorListItem:
    row = db.get(Contractor, contractor_id)
    if not row or row.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Contractor not found")
    ow = payload.overwrite
    addr = payload.address
    if addr:
        _apply_text(row, "contractor_street", addr.street, overwrite=ow)
        _apply_text(row, "contractor_house_number", addr.house_number, overwrite=ow, max_len=32)
        _apply_text(row, "contractor_postal_code", addr.postal_code, overwrite=ow, max_len=32)
        _apply_text(row, "contractor_city", addr.city, overwrite=ow, max_len=128)
        _apply_text(row, "contractor_country", addr.country, overwrite=ow, max_len=128)
    _apply_text(row, "contractor_phone", payload.phone, overwrite=ow, max_len=64)
    if payload.tax_id_pl_nip is not None:
        nip = "".join(payload.tax_id_pl_nip.split()).replace("-", "")[:32]
        if nip and (ow or not row.contractor_tax_id_pl_nip):
            row.contractor_tax_id_pl_nip = nip
    if payload.email is not None:
        email = payload.email.strip().lower()
        if email and "@" in email and (ow or not row.contractor_email):
            row.contractor_email = email[:255]
    db.commit()
    db.refresh(row)
    return ContractorListItem.model_validate(row)


def _harvest_derived(extracted: dict[str, Any] | None) -> dict[str, str]:
    if not isinstance(extracted, dict):
        return {}
    payload = extracted.get("derived_contact")
    if not isinstance(payload, dict):
        return {}
    out: dict[str, str] = {}
    addr = payload.get("address") if isinstance(payload.get("address"), dict) else None
    pools = [payload]
    if addr:
        pools.append(addr)
    mapping = {
        "street": "contractor_street",
        "house_number": "contractor_house_number",
        "postal_code": "contractor_postal_code",
        "city": "contractor_city",
        "country": "contractor_country",
        "phone": "contractor_phone",
        "email": "contractor_email",
        "tax_id_pl_nip": "contractor_tax_id_pl_nip",
    }
    for src in pools:
        for key, value in src.items():
            if not isinstance(value, (str, int)):
                continue
            text = str(value).strip()
            if not text:
                continue
            fld = mapping.get(str(key).lower())
            if fld and fld not in out:
                out[fld] = text
    return out


@router.get("/{contractor_id}/ocr-suggestions", response_model=ContractorOcrSuggestions)
def get_contractor_ocr_suggestions(
    contractor_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> ContractorOcrSuggestions:
    row = db.get(Contractor, contractor_id)
    if not row or row.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Contractor not found")
    records = db.execute(
        select(ImportItem.extracted)
        .join(Document, Document.import_item_id == ImportItem.id)
        .where(
            Document.owner_kind == "contractor",
            Document.owner_id == contractor_id,
            Document.deleted_at.is_(None),
        )
        .order_by(Document.created_at.desc())
        .limit(50)
    ).all()
    per_field: dict[str, Counter[str]] = {}
    sample_count = 0
    for (extracted,) in records:
        values = _harvest_derived(extracted)
        if not values:
            continue
        sample_count += 1
        for fld, val in values.items():
            per_field.setdefault(fld, Counter())[val] += 1
    suggestions: dict[str, list[str]] = {}
    for fld, counter in per_field.items():
        suggestions[fld] = [v for v, _ in counter.most_common(3)]
    return ContractorOcrSuggestions(
        contractor_id=contractor_id,
        sample_count=sample_count,
        suggestions=suggestions,
    )
