"""HTTP helper client for BuchhaltungsButler API."""
from __future__ import annotations

import base64
from typing import Any

import requests

from app.core.config import get_settings


settings = get_settings()


class BuchhaltungsButlerError(RuntimeError):
    pass


class BuchhaltungsButlerClient:
    def _require_auth_config(self) -> None:
        if not settings.buchhaltungsbutler_api_client:
            raise BuchhaltungsButlerError("BuchhaltungsButler API client missing")
        if not settings.buchhaltungsbutler_api_secret:
            raise BuchhaltungsButlerError("BuchhaltungsButler API secret missing")
        if not settings.buchhaltungsbutler_api_key:
            raise BuchhaltungsButlerError("BuchhaltungsButler API key missing")

    def _auth_header(self) -> str:
        raw = (
            f"{settings.buchhaltungsbutler_api_client}:"
            f"{settings.buchhaltungsbutler_api_secret}"
        )
        encoded = base64.b64encode(raw.encode("utf-8")).decode("utf-8")
        return f"Basic {encoded}"

    def _headers(self) -> dict[str, str]:
        self._require_auth_config()
        return {
            "Authorization": self._auth_header(),
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
        }

    def request(
        self,
        method: str,
        path: str,
        *,
        data: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        timeout: int | None = None,
    ) -> dict[str, Any]:
        payload = dict(data or {})
        payload.setdefault("api_key", settings.buchhaltungsbutler_api_key)
        query = dict(params or {})

        base = settings.buchhaltungsbutler_api_base.rstrip("/")
        url = f"{base}/{path.lstrip('/')}"
        response = requests.request(
            method=method.upper(),
            url=url,
            headers=self._headers(),
            data=payload,
            params=query,
            timeout=timeout or settings.buchhaltungsbutler_timeout_seconds,
        )
        if response.status_code >= 400:
            raise BuchhaltungsButlerError(
                f"BuchhaltungsButler request failed: "
                f"{response.status_code} {response.text[:500]}"
            )
        try:
            return response.json()
        except ValueError as exc:
            raise BuchhaltungsButlerError(
                "BuchhaltungsButler response is not valid JSON"
            ) from exc

    def upload_receipt(
        self,
        path: str,
        *,
        fields: dict[str, Any],
        file_name: str,
        file_bytes: bytes,
        content_type: str = "application/pdf",
        timeout: int | None = None,
    ) -> dict[str, Any]:
        """Upload a receipt PDF via multipart/form-data (receipts/upload)."""
        self._require_auth_config()
        payload = dict(fields)
        payload.setdefault("api_key", settings.buchhaltungsbutler_api_key)

        base = settings.buchhaltungsbutler_api_base.rstrip("/")
        url = f"{base}/{path.lstrip('/')}"
        response = requests.post(
            url,
            headers={"Authorization": self._auth_header(), "Accept": "application/json"},
            data=payload,
            files={"file": (file_name, file_bytes, content_type)},
            timeout=timeout or settings.buchhaltungsbutler_timeout_seconds,
        )
        if response.status_code >= 400:
            raise BuchhaltungsButlerError(
                f"BuchhaltungsButler request failed: "
                f"{response.status_code} {response.text[:500]}"
            )
        try:
            return response.json()
        except ValueError as exc:
            raise BuchhaltungsButlerError(
                "BuchhaltungsButler response is not valid JSON"
            ) from exc

    def test_auth(self) -> bool:
        self._require_auth_config()
        return True
