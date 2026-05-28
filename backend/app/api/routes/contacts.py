"""Contact prefill API."""
from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.db import get_db
from app.models.other_contact import OtherContact
from app.models.user import User
from app.services.form_create_contact import build_contact_prefill

router = APIRouter(prefix="/contacts", tags=["contacts"])


class OtherContactRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    email: str
    firma: str | None = None
    contact_label: str | None = None
    active: bool = True


def _other_contact_label(row: OtherContact) -> str:
    return (
        str(row.contact_label or "").strip()
        or str(row.firma or "").strip()
        or str(row.email or "").strip()
        or str(row.id)
    )


@router.get("/other", response_model=list[OtherContactRead], summary="List matching-only other contacts")
def list_other_contacts(
    q: str | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[OtherContactRead]:
    stmt = select(OtherContact).where(OtherContact.deleted_at.is_(None), OtherContact.active.is_(True))
    if q:
        needle = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                OtherContact.email.ilike(needle),
                OtherContact.firma.ilike(needle),
                OtherContact.contact_label.ilike(needle),
            )
        )
    stmt = stmt.order_by(OtherContact.contact_label.asc().nullslast(), OtherContact.email.asc())
    rows = db.execute(stmt).scalars().all()
    return [OtherContactRead.model_validate(row) for row in rows]


@router.get("/prefill", summary="Prefill contact create form from email/name")
def contact_prefill(
    contact_kind: str = Query(..., description="kundenkontakt|subunternehmerkontakt|lieferantenkontakt"),
    sender_email: str | None = Query(None),
    sender_name: str | None = Query(None),
    _: User = Depends(get_current_user),
) -> dict:
    return build_contact_prefill(
        contact_kind=contact_kind,
        sender_email=sender_email,
        sender_name=sender_name,
    )
