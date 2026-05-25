"""Health endpoint with DB liveness probe."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_db
from app.services.buchhaltungsbutler import (
    BuchhaltungsButlerClient,
    BuchhaltungsButlerError,
)


router = APIRouter(tags=["health"])
settings = get_settings()


@router.get("/health", summary="Liveness + DB ping")
def health(db: Session = Depends(get_db)) -> dict[str, str]:
    db_status = "ok"
    try:
        db.execute(text("SELECT 1"))
    except Exception:  # noqa: BLE001
        db_status = "down"
    return {"status": "ok", "db": db_status}


@router.get("/health/integrations", summary="Integration configuration readiness")
def integration_health() -> dict[str, object]:
    o365_ready = bool(
        settings.ms_graph_tenant_id
        and settings.ms_graph_client_id
        and settings.ms_graph_client_secret_value
    )
    gpt_ready = bool(settings.openai_api_key)
    from app.services.ocr_failure_utils import probe_openai_live_status

    openai_live = probe_openai_live_status() if gpt_ready else None

    bb_client = BuchhaltungsButlerClient()
    bb_ready = False
    bb_error: str | None = None
    try:
        bb_ready = bb_client.test_auth()
    except BuchhaltungsButlerError as exc:
        bb_error = str(exc)

    return {
        "status": "ok",
        "integrations": {
            "o365_sharepoint": {"configured": o365_ready},
            "gpt_openai": {
                "configured": gpt_ready,
                "live": openai_live,
            },
            "buchhaltungsbutler": {
                "configured": bb_ready,
                "error": bb_error,
            },
        },
    }
