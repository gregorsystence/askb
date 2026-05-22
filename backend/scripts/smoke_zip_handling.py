"""Smoke tests for mail-stage ZIP expansion."""
from __future__ import annotations

import io
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.services.zip_handling import expand_attachment_candidates, is_zip_archive


def _build_zip(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


def test_non_zip_passthrough() -> None:
    payload = b"%PDF-1.4 test"
    candidates = expand_attachment_candidates(
        attachment_name="invoice.pdf",
        mime_type="application/pdf",
        payload=payload,
    )
    assert len(candidates) == 1
    assert candidates[0].attachment_name == "invoice.pdf"
    assert candidates[0].zip_source_archive is None


def test_zip_expands_documents_only() -> None:
    payload = _build_zip(
        {
            "rechnung_a.pdf": b"%PDF-1.4 a",
            "rechnung_b.pdf": b"%PDF-1.4 b",
            "__MACOSX/._rechnung_a.pdf": b"junk",
            "readme.exe": b"bad",
            "notizen.txt": b"plain text",
        }
    )
    assert is_zip_archive(attachment_name="paket.zip", mime_type="application/zip", payload=payload)
    candidates = expand_attachment_candidates(
        attachment_name="paket.zip",
        mime_type="application/zip",
        payload=payload,
    )
    names = {c.attachment_name for c in candidates}
    assert names == {"rechnung_a.pdf", "rechnung_b.pdf", "notizen.txt"}
    assert all(c.zip_source_archive == "paket.zip" for c in candidates)


def test_zip_without_supported_docs_returns_empty() -> None:
    payload = _build_zip({"only.exe": b"MZ"})
    candidates = expand_attachment_candidates(
        attachment_name="tools.zip",
        mime_type="application/zip",
        payload=payload,
    )
    assert candidates == []


def main() -> None:
    test_non_zip_passthrough()
    test_zip_expands_documents_only()
    test_zip_without_supported_docs_returns_empty()
    print("smoke_zip_handling_ok")


if __name__ == "__main__":
    main()
