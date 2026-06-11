"""IASP standalone exclude subsystem (Phase 1 — manual).

Keeps a persistent hidden JSON store of message IDs that belong to IASP-related
mails the user has explicitly excluded from the management system.  Excluded mails
are suppressed before and during ingest so they never reappear in stage, queue, or
documents_emails after they have been excluded.

This module is intentionally self-contained and does NOT touch any classification
or heuristic engine symbols.
"""
from __future__ import annotations

import fcntl
import json
import os
import re
import tempfile
from pathlib import Path

# Path relative to this file: backend/app/services/ → backend/data/
IASP_EXCLUDE_PATH: Path = Path(__file__).resolve().parents[2] / "data" / "iasp_excluded_mails.json"

# ─── Detection ────────────────────────────────────────────────────────────────

_IASP_TOKENS: tuple[str, ...] = (
    "iasp",
    "6161578948",
    "616-157-89-48",
    "iasp spółka",
    "iasp spolka",
    "iasp sp. z o.o.",
    "iasp sp. z o.o",
    "iasp sp. z",
    "iasp spółka z ograniczoną odpowiedzialnością",
    "iasp spółka z ograniczoną",
)

IASP_SAFE_DOC_TOKENS: tuple[str, ...] = (
    "6161578948",
    "616-157-89-48",
    "iasp spółka",
    "iasp spolka",
    "iasp sp. z o.o.",
    "iasp sp. z o.o",
    "iasp sp. z",
    "iasp spółka z ograniczoną odpowiedzialnością",
    "iasp spółka z ograniczoną",
)

_IASP_MANDANT_TOKENS: tuple[str, ...] = (
    "askb",
    "askb anlagenservice",
    "kai bischoff",
    "anlagenservice bischoff",
)


def _normalize_ws(text: str) -> str:
    """Lowercase + collapse whitespace runs to single space."""
    return re.sub(r"\s+", " ", text.lower()).strip()


def detect_iasp_related(
    subject: str | None,
    text: str | None,
    *,
    attachment_filenames: list[str] | None = None,
    document_text: str | None = None,
) -> bool:
    """Return True if subject, body text, attachment filenames, or document text reference IASP.

    This is a UI/exclude hint only — it does NOT affect classification_type or
    entity matching.
    """
    blob = _normalize_ws(f"{subject or ''}\n{text or ''}")
    if any(tok in blob for tok in _IASP_TOKENS):
        return True
    if attachment_filenames:
        fname_blob = _normalize_ws(" ".join(attachment_filenames))
        if any(tok in fname_blob for tok in _IASP_TOKENS):
            return True
    if document_text:
        doc_blob = _normalize_ws(document_text)
        if any(tok in doc_blob for tok in _IASP_TOKENS):
            return True
    return False


def detect_iasp_mandant_invoice(
    subject: str | None,
    text: str | None,
    *,
    document_text: str | None = None,
) -> bool:
    """Return True if IASP content also references a known ASKB/Mandant entity.

    IASP-to-Mandant invoices (and vice versa) are legitimate business documents
    and should NOT be auto-excluded.
    """
    blob = _normalize_ws(
        f"{subject or ''}\n{text or ''}\n{document_text or ''}"
    )
    return any(tok in blob for tok in _IASP_MANDANT_TOKENS)


# ─── JSON store helpers ────────────────────────────────────────────────────────

def _ensure_store() -> None:
    """Create the JSON store file if it does not exist."""
    IASP_EXCLUDE_PATH.parent.mkdir(parents=True, exist_ok=True)
    if not IASP_EXCLUDE_PATH.exists():
        IASP_EXCLUDE_PATH.write_text("{}", encoding="utf-8")


def load_excluded() -> dict[str, dict]:
    """Return the full exclusion dict {message_id_o365: metadata}."""
    _ensure_store()
    try:
        raw = IASP_EXCLUDE_PATH.read_text(encoding="utf-8").strip()
        return json.loads(raw) if raw else {}
    except (json.JSONDecodeError, OSError):
        return {}


def _save_excluded(data: dict[str, dict]) -> None:
    """Atomically write the exclusion dict (temp-replace pattern)."""
    _ensure_store()
    fd, tmp_path = tempfile.mkstemp(
        dir=IASP_EXCLUDE_PATH.parent, prefix=".iasp_excluded_tmp_"
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
        os.replace(tmp_path, IASP_EXCLUDE_PATH)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def is_iasp_excluded(message_id_o365: str) -> bool:
    """Return True if the given message_id_o365 is in the exclude list."""
    if not message_id_o365:
        return False
    return message_id_o365 in load_excluded()


def excluded_message_ids() -> set[str]:
    """Return the set of all excluded message_id_o365 values (for bulk checks)."""
    return set(load_excluded().keys())


def add_iasp_exclusion(
    *,
    mailbox: str | None,
    message_id_o365: str,
    internet_message_id: str | None = None,
    subject: str | None = None,
    sender_email: str | None = None,
    reason: str = "manual_iasp_checkbox",
) -> None:
    """Add a message to the IASP exclude list.

    Thread/process-safe via advisory file lock.  Idempotent — re-adding an
    already-excluded message updates its metadata in-place.
    """
    if not message_id_o365:
        return
    _ensure_store()

    lock_path = IASP_EXCLUDE_PATH.with_suffix(".lock")
    with open(lock_path, "w", encoding="utf-8") as lock_fh:
        fcntl.flock(lock_fh, fcntl.LOCK_EX)
        try:
            data = load_excluded()
            from datetime import datetime, timezone
            data[message_id_o365] = {
                "mailbox": mailbox,
                "message_id_o365": message_id_o365,
                "internet_message_id": internet_message_id,
                "subject": subject,
                "sender_email": sender_email,
                "reason": reason,
                "excluded_at": datetime.now(timezone.utc).isoformat(),
            }
            _save_excluded(data)
        finally:
            fcntl.flock(lock_fh, fcntl.LOCK_UN)
