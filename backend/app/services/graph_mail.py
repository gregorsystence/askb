"""Microsoft Graph Mail helper client (app-only)."""
from __future__ import annotations

from dataclasses import dataclass
import time
from typing import Any

import requests

from app.core.config import get_settings
from app.services.mail_body import html_to_plain_text


settings = get_settings()


def _sanitize_surrogates(text: str) -> str:
    """Replace lone Unicode surrogate characters with U+FFFD so they can be stored in UTF-8."""
    if not text:
        return text
    try:
        return text.encode("utf-8", errors="surrogatepass").decode("utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        return text.encode("ascii", errors="replace").decode("ascii")


class GraphMailError(RuntimeError):
    pass


@dataclass
class GraphMessageBody:
    content_type: str
    plain_text: str
    html: str | None = None
    preview: str | None = None


@dataclass
class GraphMessage:
    id: str
    internet_message_id: str | None
    conversation_id: str | None
    subject: str | None
    sender_name: str | None
    sender_email: str | None
    received_at: str | None
    sent_at: str | None
    body_preview: str | None
    has_attachments: bool
    parent_folder_id: str | None = None
    to_recipients: list[str] | None = None


@dataclass
class GraphAttachmentMeta:
    id: str
    name: str
    content_type: str | None
    size: int | None
    is_inline: bool
    odata_type: str | None = None


@dataclass
class GraphMailFolder:
    id: str
    display_name: str | None
    parent_folder_id: str | None


@dataclass
class GraphMessagePage:
    messages: list[GraphMessage]
    next_link: str | None


class GraphMailClient:
    def __init__(self) -> None:
        self._token: str | None = None

    def _require_auth_config(self) -> None:
        if not settings.ms_graph_tenant_id or not settings.ms_graph_client_id:
            raise GraphMailError("MS Graph tenant/client config missing")
        if not settings.ms_graph_client_secret_value:
            raise GraphMailError("MS Graph client secret missing")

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
            raise GraphMailError(f"Token request failed: {resp.status_code} {resp.text[:400]}")
        token = (resp.json() or {}).get("access_token")
        if not token:
            raise GraphMailError("No access token returned by MS Graph")
        self._token = str(token)
        return self._token

    def _headers(self) -> dict[str, str]:
        token = self._token or self._fetch_token()
        return {"Authorization": f"Bearer {token}"}

    def _request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        base = settings.ms_graph_base.rstrip("/")
        url = f"{base}/{path.lstrip('/')}"
        return self._request_url(method, url, **kwargs)

    def _request_url(self, method: str, url: str, **kwargs: Any) -> dict[str, Any]:
        attempts = 0
        while True:
            attempts += 1
            resp = requests.request(method, url, headers=self._headers(), timeout=60, **kwargs)
            if resp.status_code == 401:
                self._fetch_token()
                resp = requests.request(method, url, headers=self._headers(), timeout=60, **kwargs)

            if resp.status_code in {429, 500, 502, 503, 504} and attempts < 6:
                retry_after = resp.headers.get("Retry-After")
                delay = float(retry_after) if retry_after and retry_after.isdigit() else min(2 ** attempts, 15)
                time.sleep(delay)
                continue

            if resp.status_code >= 400:
                raise GraphMailError(f"Graph request failed: {resp.status_code} {resp.text[:500]}")
            if resp.text:
                try:
                    return resp.json()
                except ValueError:
                    return {}
            return {}

    _GRAPH_MESSAGE_SELECT = (
        "id,internetMessageId,conversationId,subject,from,toRecipients,ccRecipients,"
        "receivedDateTime,sentDateTime,bodyPreview,hasAttachments,parentFolderId"
    )

    @staticmethod
    def _extract_recipient_addresses(raw: dict[str, Any]) -> list[str]:
        out: list[str] = []
        for key in ("toRecipients", "ccRecipients"):
            rows = raw.get(key) or []
            if not isinstance(rows, list):
                continue
            for row in rows:
                if not isinstance(row, dict):
                    continue
                email_obj = row.get("emailAddress") or {}
                addr = email_obj.get("address") if isinstance(email_obj, dict) else None
                low = str(addr or "").strip().lower()
                if low and low not in out:
                    out.append(low)
        return out[:20]

    @staticmethod
    def _to_message(raw: dict[str, Any]) -> GraphMessage:
        from_obj = raw.get("from") or {}
        email_address = (from_obj.get("emailAddress") or {}) if isinstance(from_obj, dict) else {}
        return GraphMessage(
            id=str(raw.get("id") or ""),
            internet_message_id=raw.get("internetMessageId"),
            conversation_id=raw.get("conversationId"),
            subject=raw.get("subject"),
            sender_name=email_address.get("name"),
            sender_email=email_address.get("address"),
            received_at=raw.get("receivedDateTime"),
            sent_at=raw.get("sentDateTime"),
            body_preview=raw.get("bodyPreview"),
            has_attachments=bool(raw.get("hasAttachments")),
            parent_folder_id=raw.get("parentFolderId"),
            to_recipients=GraphMailClient._extract_recipient_addresses(raw),
        )

    @staticmethod
    def _to_attachment(raw: dict[str, Any]) -> GraphAttachmentMeta:
        return GraphAttachmentMeta(
            id=str(raw.get("id") or ""),
            name=str(raw.get("name") or ""),
            content_type=raw.get("contentType"),
            size=raw.get("size"),
            is_inline=bool(raw.get("isInline")),
            odata_type=raw.get("@odata.type"),
        )

    def preflight(self, mailbox: str) -> None:
        self._request(
            "GET",
            f"/users/{mailbox}/mailFolders/inbox/messages",
            params={"$top": 1, "$select": "id"},
        )

    def preflight_send(self, mailbox: str) -> None:
        """Verify Mail.Send permission via lightweight mailbox metadata read."""
        self._request(
            "GET",
            f"/users/{mailbox}",
            params={"$select": "id,mail,userPrincipalName"},
        )

    def send_mail(self, mailbox: str, *, message: dict[str, Any]) -> None:
        payload = {"message": message, "saveToSentItems": True}
        self._request("POST", f"/users/{mailbox}/sendMail", json=payload)

    def reply_to_message(
        self,
        mailbox: str,
        message_id: str,
        *,
        comment: str,
        comment_html: str | None = None,
        attachments: list[dict[str, Any]] | None = None,
    ) -> None:
        # Graph rejects payloads that set both `comment` and `message.body`.
        if comment_html or attachments:
            body: dict[str, Any] = {
                "message": {
                    "body": {
                        "contentType": "HTML" if comment_html else "Text",
                        "content": comment_html if comment_html else (comment or ""),
                    }
                }
            }
            if attachments:
                body["message"]["attachments"] = attachments
        else:
            body = {"comment": comment or ""}
        self._request("POST", f"/users/{mailbox}/messages/{message_id}/reply", json=body)

    @staticmethod
    def _to_folder(raw: dict[str, Any]) -> GraphMailFolder:
        return GraphMailFolder(
            id=str(raw.get("id") or ""),
            display_name=raw.get("displayName"),
            parent_folder_id=raw.get("parentFolderId"),
        )

    def list_mail_folders(self, mailbox: str) -> list[GraphMailFolder]:
        return self.list_mail_folders_recursive(mailbox)

    def list_mail_folders_recursive(self, mailbox: str) -> list[GraphMailFolder]:
        folders: list[GraphMailFolder] = []
        queue: list[str] = [""]
        seen: set[str] = set()
        while queue:
            suffix = queue.pop(0)
            path = f"/users/{mailbox}/mailFolders{('/' + suffix) if suffix else ''}"
            payload = self._request(
                "GET",
                path,
                params={"$top": 200, "$select": "id,displayName,parentFolderId"},
            )
            rows = payload.get("value") or []
            for raw in rows:
                if not isinstance(raw, dict):
                    continue
                folder = self._to_folder(raw)
                if folder.id in seen:
                    continue
                seen.add(folder.id)
                folders.append(folder)
                queue.append(f"{folder.id}/childFolders")
        return folders

    def _list_mail_folders_flat_legacy(self, mailbox: str) -> list[GraphMailFolder]:
        folders: list[GraphMailFolder] = []
        payload = self._request(
            "GET",
            f"/users/{mailbox}/mailFolders",
            params={"$top": 200, "$select": "id,displayName,parentFolderId"},
        )
        while True:
            rows = payload.get("value") or []
            folders.extend(self._to_folder(r) for r in rows if isinstance(r, dict))
            next_link = payload.get("@odata.nextLink")
            if not next_link:
                break
            payload = self._request_url("GET", str(next_link))
        return folders

    def list_messages_page(
        self,
        mailbox: str,
        *,
        top: int = 100,
        next_link: str | None = None,
    ) -> GraphMessagePage:
        if next_link:
            payload = self._request_url("GET", next_link)
        else:
            payload = self._request(
                "GET",
                f"/users/{mailbox}/messages",
                params={
                    "$top": max(1, min(int(top), 200)),
                    "$select": self._GRAPH_MESSAGE_SELECT,
                    "$orderby": "receivedDateTime DESC",
                },
            )
        rows = payload.get("value") or []
        return GraphMessagePage(
            messages=[self._to_message(r) for r in rows if isinstance(r, dict)],
            next_link=payload.get("@odata.nextLink"),
        )

    def list_folder_messages_page(
        self,
        mailbox: str,
        *,
        folder_id: str,
        top: int = 100,
        next_link: str | None = None,
    ) -> GraphMessagePage:
        if next_link:
            payload = self._request_url("GET", next_link)
        else:
            payload = self._request(
                "GET",
                f"/users/{mailbox}/mailFolders/{folder_id}/messages",
                params={
                    "$top": max(1, min(int(top), 200)),
                    "$select": self._GRAPH_MESSAGE_SELECT,
                    "$orderby": "receivedDateTime DESC",
                },
            )
        rows = payload.get("value") or []
        return GraphMessagePage(
            messages=[self._to_message(r) for r in rows if isinstance(r, dict)],
            next_link=payload.get("@odata.nextLink"),
        )

    def get_message(self, mailbox: str, message_id: str) -> GraphMessage:
        payload = self._request(
            "GET",
            f"/users/{mailbox}/messages/{message_id}",
            params={
                "$select": self._GRAPH_MESSAGE_SELECT,
            },
        )
        if not isinstance(payload, dict) or not payload.get("id"):
            raise GraphMailError(f"Graph message not found: {message_id}")
        return self._to_message(payload)

    def fetch_message_body(self, mailbox: str, message_id: str) -> GraphMessageBody:
        payload = self._request(
            "GET",
            f"/users/{mailbox}/messages/{message_id}",
            params={"$select": "body,bodyPreview"},
        )
        if not isinstance(payload, dict) or not payload.get("id"):
            raise GraphMailError(f"Graph message not found: {message_id}")
        body_obj = payload.get("body") if isinstance(payload.get("body"), dict) else {}
        content_type = str(body_obj.get("contentType") or "text").strip().lower()
        raw_content = str(body_obj.get("content") or "")
        # Strip lone surrogate characters that cannot be encoded as UTF-8 (psycopg/PG error)
        raw_content = _sanitize_surrogates(raw_content)
        preview = _sanitize_surrogates(str(payload.get("bodyPreview") or "").strip()) or None
        if content_type == "html":
            plain = html_to_plain_text(raw_content)
            return GraphMessageBody(
                content_type="html",
                plain_text=plain,
                html=raw_content,
                preview=preview,
            )
        plain = raw_content.strip()
        return GraphMessageBody(
            content_type="text",
            plain_text=plain,
            html=None,
            preview=preview,
        )

    def list_messages_with_attachments(
        self,
        mailbox: str,
        *,
        top: int = 50,
        folder: str = "inbox",
    ) -> list[GraphMessage]:
        limit = max(1, min(int(top), 200))
        query = {
            "$top": limit,
            "$filter": "hasAttachments eq true",
            "$select": self._GRAPH_MESSAGE_SELECT,
            "$orderby": "receivedDateTime DESC",
        }
        try:
            payload = self._request(
                "GET",
                f"/users/{mailbox}/mailFolders/{folder}/messages",
                params=query,
            )
            rows = payload.get("value") or []
            return [self._to_message(r) for r in rows if isinstance(r, dict)]
        except GraphMailError as exc:
            # Some mailboxes reject this filter/sort combo with "InefficientFilter".
            # Fallback: fetch sorted pages and apply hasAttachments filter client-side.
            if "InefficientFilter" not in str(exc):
                raise

        collected: list[GraphMessage] = []
        payload = self._request(
            "GET",
            f"/users/{mailbox}/mailFolders/{folder}/messages",
            params={
                "$top": min(limit, 100),
                "$select": self._GRAPH_MESSAGE_SELECT,
                "$orderby": "receivedDateTime DESC",
            },
        )
        while True:
            rows = payload.get("value") or []
            for row in rows:
                if not isinstance(row, dict):
                    continue
                if not bool(row.get("hasAttachments")):
                    continue
                collected.append(self._to_message(row))
                if len(collected) >= limit:
                    return collected

            next_url = payload.get("@odata.nextLink")
            if not next_url:
                break
            payload = self._request_url("GET", str(next_url))

        return collected

    def list_attachments(self, mailbox: str, message_id: str) -> list[GraphAttachmentMeta]:
        payload = self._request(
            "GET",
            f"/users/{mailbox}/messages/{message_id}/attachments",
            params={"$top": 200},
        )
        rows = payload.get("value") or []
        return [self._to_attachment(r) for r in rows if isinstance(r, dict)]

    def download_file_attachment_bytes(self, mailbox: str, message_id: str, attachment_id: str) -> bytes:
        payload: dict[str, Any] = {}
        try:
            payload = self._request(
                "GET",
                f"/users/{mailbox}/messages/{message_id}/attachments/{attachment_id}/microsoft.graph.fileAttachment",
                params={"$select": "id,name,contentBytes,@odata.type"},
            )
        except GraphMailError:
            payload = self._request(
                "GET",
                f"/users/{mailbox}/messages/{message_id}/attachments/{attachment_id}",
            )
        content = payload.get("contentBytes")
        if not content:
            raise GraphMailError("Attachment has no contentBytes (not a file attachment)")
        import base64

        return base64.b64decode(content)
