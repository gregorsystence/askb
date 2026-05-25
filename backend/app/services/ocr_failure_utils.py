"""Shared OCR failure parsing for API payloads and tracking."""
from __future__ import annotations

import time
from collections import defaultdict
from typing import Any

import requests

from app.core.config import get_settings

_ERROR_PREFIXES = (
    "analyze_failed:",
    "vision_error:",
    "local_ocr_error:",
)

_QUOTA_MARKERS = ("429", "quota", "insufficient_quota")

_OPENAI_PROBE_CACHE: dict[str, Any] = {"checked_at": 0.0, "payload": None}
_OPENAI_PROBE_TTL_SECONDS = 300.0


def probe_openai_live_status(*, force: bool = False) -> dict[str, Any]:
    """Live OpenAI availability (not DB history). Cached ~5 min for tracking polls."""
    now = time.monotonic()
    cached = _OPENAI_PROBE_CACHE.get("payload")
    if (
        not force
        and cached is not None
        and (now - float(_OPENAI_PROBE_CACHE.get("checked_at") or 0.0)) < _OPENAI_PROBE_TTL_SECONDS
    ):
        return dict(cached)

    settings = get_settings()
    if not settings.openai_api_key:
        payload = {
            "configured": False,
            "reachable": False,
            "quota_ok": False,
            "http_status": None,
            "detail": "OpenAI API-Key nicht konfiguriert",
            "checked_at_epoch": int(time.time()),
        }
        _OPENAI_PROBE_CACHE["checked_at"] = now
        _OPENAI_PROBE_CACHE["payload"] = payload
        return dict(payload)

    try:
        resp = requests.get(
            "https://api.openai.com/v1/models",
            headers={"Authorization": f"Bearer {settings.openai_api_key}"},
            timeout=15,
        )
        body = resp.text[:500]
        low = body.lower()
        quota_exhausted = resp.status_code == 429 or any(m in low for m in _QUOTA_MARKERS)
        if resp.status_code == 200:
            detail = "OpenAI API-Key gültig (Live-Check ohne Chat-Kosten)"
            payload = {
                "configured": True,
                "reachable": True,
                "quota_ok": True,
                "http_status": resp.status_code,
                "detail": detail,
                "checked_at_epoch": int(time.time()),
            }
        elif quota_exhausted:
            payload = {
                "configured": True,
                "reachable": True,
                "quota_ok": False,
                "http_status": resp.status_code,
                "detail": f"OpenAI Live-Check: Quota/Billing ({resp.status_code})",
                "checked_at_epoch": int(time.time()),
            }
        else:
            payload = {
                "configured": True,
                "reachable": False,
                "quota_ok": False,
                "http_status": resp.status_code,
                "detail": f"OpenAI Live-Check fehlgeschlagen ({resp.status_code}): {body[:180]}",
                "checked_at_epoch": int(time.time()),
            }
    except Exception as exc:
        payload = {
            "configured": True,
            "reachable": False,
            "quota_ok": False,
            "http_status": None,
            "detail": f"OpenAI Live-Check Netzwerkfehler: {exc}",
            "checked_at_epoch": int(time.time()),
        }

    _OPENAI_PROBE_CACHE["checked_at"] = now
    _OPENAI_PROBE_CACHE["payload"] = payload
    return dict(payload)


def derive_analysis_error(flags: list[str]) -> str | None:
    """Human-readable error from analysis_flags (vision/local/analyze)."""
    for prefix in _ERROR_PREFIXES:
        for raw in flags:
            token = str(raw or "")
            if not token.startswith(prefix):
                continue
            message = token.split(":", 1)[1].strip() if ":" in token else token
            low = message.lower()
            if any(marker in low or marker in message for marker in _QUOTA_MARKERS):
                return "OpenAI-Quota erschöpft (429) — lokale OCR nutzen oder Billing prüfen"
            if prefix == "local_ocr_error:" and "tesseract_not_installed" in low:
                return "Tesseract nicht installiert — apt install tesseract-ocr tesseract-ocr-deu tesseract-ocr-pol"
            return message[:500] if message else None
    return None


def classify_ocr_failure_bucket(flags: list[str]) -> str:
    for raw in flags:
        token = str(raw or "")
        if token.startswith("vision_error:"):
            body = token.split(":", 1)[1] if ":" in token else ""
            low = body.lower()
            if any(m in body or m in low for m in _QUOTA_MARKERS):
                return "vision_quota_429"
            return "vision_api_error"
        if token.startswith("local_ocr_error:"):
            return "local_ocr_error"
        if token.startswith("analyze_failed:"):
            return "analyze_exception"
    return "other"


def build_ocr_failure_breakdown(flag_rows: list[list[str]]) -> dict[str, int]:
    breakdown: dict[str, int] = defaultdict(int)
    for flags in flag_rows:
        breakdown[classify_ocr_failure_bucket(flags)] += 1
    return dict(breakdown)


def build_ocr_alert(
    breakdown: dict[str, int],
    *,
    sample_attachment_ids: list[str] | None = None,
    live_openai: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    total = sum(int(v) for v in breakdown.values())
    if total <= 0:
        return None
    quota = int(breakdown.get("vision_quota_429") or 0)
    local_err = int(breakdown.get("local_ocr_error") or 0)
    live = dict(live_openai or {})
    live_quota_ok = bool(live.get("quota_ok"))
    if quota >= max(3, total // 2):
        if live_quota_ok:
            return {
                "level": "warning",
                "code": "openai_quota_historical",
                "message": (
                    f"{quota} historische OpenAI-429-Fehler in der DB — "
                    "Live-Check: Credits verfügbar. "
                    "Fehlgeschlagene Anhänge erneut einreihen (OCR-Reparatur/Nacht-Job)."
                ),
                "count": quota,
                "historical": True,
                "live_openai": live,
                "sample_attachment_ids": list(sample_attachment_ids or [])[:5],
            }
        return {
            "level": "critical",
            "code": "openai_quota_exhausted",
            "message": live.get("detail")
            or "OpenAI-Quota erschöpft — Vision-OCR blockiert; lokale OCR oder Billing prüfen",
            "count": quota,
            "historical": False,
            "live_openai": live,
            "sample_attachment_ids": list(sample_attachment_ids or [])[:5],
        }
    if local_err >= max(3, total // 2):
        return {
            "level": "warning",
            "code": "local_ocr_unavailable",
            "message": "Lokale Tesseract-OCR fehlgeschlagen — System-Pakete prüfen",
            "count": local_err,
            "sample_attachment_ids": list(sample_attachment_ids or [])[:5],
        }
    return None


def sanitize_text_for_db(value: str | None) -> str | None:
    """Remove UTF-16 surrogates that break PostgreSQL text columns."""
    if value is None:
        return None
    text = str(value)
    if not text:
        return None
    return text.encode("utf-8", errors="surrogatepass").decode("utf-8", errors="replace")


__all__ = [
    "build_ocr_alert",
    "build_ocr_failure_breakdown",
    "classify_ocr_failure_bucket",
    "derive_analysis_error",
    "probe_openai_live_status",
    "sanitize_text_for_db",
]
