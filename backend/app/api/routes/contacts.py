"""Contact prefill API."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from app.api.deps import get_current_user
from app.models.user import User
from app.services.form_create_contact import build_contact_prefill

router = APIRouter(prefix="/contacts", tags=["contacts"])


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
