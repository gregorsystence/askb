"""Microsoft Graph + SharePoint helper client."""
from __future__ import annotations

import base64
from dataclasses import dataclass
from typing import Any

import requests

from app.core.config import get_settings


settings = get_settings()


class SharePointError(RuntimeError):
    pass


@dataclass
class SharePointItem:
    id: str
    name: str
    is_folder: bool
    web_url: str | None
    size: int | None
    last_modified: str | None
    drive_id: str | None = None
    parent_item_id: str | None = None


def _encode_share_url(url: str) -> str:
    raw = base64.b64encode(url.encode("utf-8")).decode("utf-8")
    safe = raw.rstrip("=").replace("/", "_").replace("+", "-")
    return f"u!{safe}"


class SharePointClient:
    def __init__(self) -> None:
        self._token: str | None = None

    def _require_auth_config(self) -> None:
        if not settings.ms_graph_tenant_id or not settings.ms_graph_client_id:
            raise SharePointError("MS Graph tenant/client config missing")
        if not settings.ms_graph_client_secret_value:
            raise SharePointError("MS Graph client secret missing")

    def _fetch_token(self) -> str:
        self._require_auth_config()
        token_url = f"https://login.microsoftonline.com/{settings.ms_graph_tenant_id}/oauth2/v2.0/token"
        payload = {
            "client_id": settings.ms_graph_client_id,
            "client_secret": settings.ms_graph_client_secret_value,
            "scope": settings.ms_graph_scope,
            "grant_type": "client_credentials",
        }
        resp = requests.post(token_url, data=payload, timeout=30)
        if resp.status_code >= 400:
            raise SharePointError(f"Token request failed: {resp.status_code} {resp.text[:400]}")
        data = resp.json()
        token = data.get("access_token")
        if not token:
            raise SharePointError("No access token returned by MS Graph")
        self._token = token
        return token

    def _headers(self) -> dict[str, str]:
        token = self._token or self._fetch_token()
        return {"Authorization": f"Bearer {token}"}

    def _request(self, method: str, path: str, **kwargs: Any) -> requests.Response:
        base = settings.ms_graph_base.rstrip("/")
        url = f"{base}/{path.lstrip('/')}"
        extra_headers = dict(kwargs.pop("headers", {}) or {})
        headers = {**self._headers(), **extra_headers}
        resp = requests.request(method, url, headers=headers, timeout=60, **kwargs)
        if resp.status_code == 401:
            self._fetch_token()
            headers = {**self._headers(), **extra_headers}
            resp = requests.request(method, url, headers=headers, timeout=60, **kwargs)
        if resp.status_code >= 400:
            raise SharePointError(f"Graph request failed: {resp.status_code} {resp.text[:500]}")
        return resp

    @staticmethod
    def _to_item(raw: dict[str, Any]) -> SharePointItem:
        return SharePointItem(
            id=str(raw.get("id") or ""),
            name=str(raw.get("name") or ""),
            is_folder=bool(raw.get("folder")),
            web_url=raw.get("webUrl"),
            size=raw.get("size"),
            last_modified=raw.get("lastModifiedDateTime"),
            drive_id=(raw.get("parentReference") or {}).get("driveId"),
            parent_item_id=(raw.get("parentReference") or {}).get("id"),
        )

    def resolve_shared_folder(self, share_url: str) -> SharePointItem:
        encoded = _encode_share_url(share_url)
        resp = self._request("GET", f"/shares/{encoded}/driveItem")
        return self._to_item(resp.json())

    def list_children_by_item(self, drive_id: str, item_id: str) -> list[SharePointItem]:
        resp = self._request("GET", f"/drives/{drive_id}/items/{item_id}/children")
        rows = resp.json().get("value", [])
        return [self._to_item(x) for x in rows]

    def find_child_by_name(self, drive_id: str, parent_item_id: str, name: str) -> SharePointItem | None:
        needle = str(name or "").strip().lower()
        if not needle:
            return None
        for child in self.list_children_by_item(drive_id, parent_item_id):
            if str(child.name or "").strip().lower() == needle:
                return child
        return None

    def list_files_recursive(self, drive_id: str, item_id: str) -> list[SharePointItem]:
        results: list[SharePointItem] = []
        queue = [item_id]
        while queue:
            current = queue.pop(0)
            for child in self.list_children_by_item(drive_id, current):
                if child.is_folder:
                    queue.append(child.id)
                else:
                    results.append(child)
        return results

    def download_file(self, drive_id: str, item_id: str) -> bytes:
        resp = self._request("GET", f"/drives/{drive_id}/items/{item_id}/content")
        return resp.content

    def get_item(self, drive_id: str, item_id: str) -> SharePointItem:
        resp = self._request("GET", f"/drives/{drive_id}/items/{item_id}")
        return self._to_item(resp.json())

    def rename_item(self, drive_id: str, item_id: str, new_name: str) -> SharePointItem:
        resp = self._request(
            "PATCH",
            f"/drives/{drive_id}/items/{item_id}",
            json={"name": new_name},
        )
        return self._to_item(resp.json())

    def ensure_child_folder(self, drive_id: str, parent_item_id: str, folder_name: str) -> SharePointItem:
        normalized = str(folder_name or "").strip()
        if not normalized:
            raise SharePointError("folder_name is required")
        children = self.list_children_by_item(drive_id, parent_item_id)
        for child in children:
            if child.is_folder and child.name.strip().lower() == normalized.lower():
                return child
        resp = self._request(
            "POST",
            f"/drives/{drive_id}/items/{parent_item_id}/children",
            json={
                "name": normalized,
                "folder": {},
                "@microsoft.graph.conflictBehavior": "rename",
            },
        )
        return self._to_item(resp.json())

    def upload_file_to_folder(
        self,
        *,
        drive_id: str,
        parent_item_id: str,
        file_name: str,
        content: bytes,
    ) -> SharePointItem:
        name = str(file_name or "").strip()
        if not name:
            raise SharePointError("file_name is required")
        path = f"/drives/{drive_id}/items/{parent_item_id}:/{name}:/content"
        resp = self._request(
            "PUT",
            path,
            data=content,
            headers={
                **self._headers(),
                "Content-Type": "application/octet-stream",
            },
        )
        return self._to_item(resp.json())
