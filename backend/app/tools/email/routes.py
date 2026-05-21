"""Email tool routes."""
from __future__ import annotations

from pydantic import BaseModel, EmailStr
from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import get_current_user
from app.core.config import get_settings
from app.models.user import User
from app.tools.email.graph_send import GraphMailError, send_mail

router = APIRouter(prefix="/tools/email", tags=["tools-email"])
settings = get_settings()


class SendMailRequest(BaseModel):
    to: list[EmailStr]
    subject: str
    body_html: str
    mailbox: str | None = None


@router.post("/send")
def send_email_tool(
    payload: SendMailRequest,
    _: User = Depends(get_current_user),
) -> dict:
    mailbox = payload.mailbox or settings.ms_graph_mailbox_user or "kai@askb.eu"
    try:
        send_mail(
            mailbox=mailbox,
            to=[str(x) for x in payload.to],
            subject=payload.subject,
            body_html=payload.body_html,
        )
    except GraphMailError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"status": "sent", "mailbox": mailbox}
