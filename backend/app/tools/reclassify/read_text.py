"""Step 1: unified text read for reclassification pipeline."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy.orm import Session

from app.services.classification_read_pdf import read_pdf_for_classification
from app.services.document_office_convert import convert_office_to_pdf, is_office_document
from app.tools.reclassify.ocr_cache import get_ocr_cache, upsert_ocr_cache


@dataclass(slots=True)
class ReadTextResult:
    text_original: str
    text_german: str | None
    read_source: str
    cache_hit: bool = False
    flags: list[str] = field(default_factory=list)


def read_document_text(
    db: Session,
    *,
    content_hash: str | None,
    file_path: str | None,
    filename: str | None,
    mime_type: str | None,
    contractor_hint: str | None = None,
    existing_text_original: str | None = None,
    existing_text_german: str | None = None,
) -> ReadTextResult:
    flags: list[str] = []
    own_text = str(existing_text_original or "").strip()
    own_de = str(existing_text_german or "").strip() or None
    if own_text:
        if content_hash:
            upsert_ocr_cache(
                db,
                content_hash=content_hash,
                text_original=own_text,
                text_german=own_de,
                source="attachment_self",
                flags=["existing_attachment_text"],
                file_name=filename,
                mime_type=mime_type,
            )
        return ReadTextResult(
            text_original=own_text[:20000],
            text_german=(own_de or "")[:20000] or None,
            read_source="attachment_self",
            cache_hit=True,
            flags=["existing_attachment_text"],
        )

    if content_hash:
        cached = get_ocr_cache(db, content_hash=content_hash)
        if cached and str(cached.text_original or "").strip():
            return ReadTextResult(
                text_original=str(cached.text_original)[:20000],
                text_german=(str(cached.text_german or "")[:20000] or None),
                read_source=f"ocr_cache:{cached.extraction_source or 'cache'}",
                cache_hit=True,
                flags=list((cached.vision_flags or {}).get("flags") or []),
            )

    path = Path(str(file_path or ""))
    if not path.is_file():
        return ReadTextResult(text_original="", text_german=None, read_source="empty", flags=["file_missing"])

    name_low = (filename or path.name).lower()
    mime_low = (mime_type or "").lower()
    payload = path.read_bytes()

    if name_low.endswith(".pdf") or "pdf" in mime_low:
        pdf_result = read_pdf_for_classification(
            pdf_bytes=payload,
            filename=filename or path.name,
            contractor_hint=contractor_hint,
        )
        flags.extend(pdf_result.flags)
        text_original = (pdf_result.text_original or "").strip()
        text_german = (pdf_result.text_german or "").strip() or None
        read_source = pdf_result.read_source
    elif name_low.endswith((".xls", ".xlsx")):
        from app.services.spreadsheet_preview import build_spreadsheet_preview

        preview = build_spreadsheet_preview(path)
        cells: list[str] = []
        for sheet in preview.get("sheets") or []:
            for row in sheet.get("rows") or []:
                for cell in row.get("cells") or []:
                    val = str(cell.get("value") or "").strip()
                    if val:
                        cells.append(val)
        text_original = " ".join(cells)[:20000]
        text_german = None
        read_source = "spreadsheet_cells"
        flags.append("spreadsheet_text_from_cells")
    elif is_office_document(mime_type=mime_type, filename=filename or path.name):
        pdf_path = convert_office_to_pdf(source_path=path)
        if pdf_path.is_file():
            pdf_result = read_pdf_for_classification(
                pdf_bytes=pdf_path.read_bytes(),
                filename=pdf_path.name,
                contractor_hint=contractor_hint,
            )
            flags.extend(pdf_result.flags)
            text_original = (pdf_result.text_original or "").strip()
            text_german = (pdf_result.text_german or "").strip() or None
            read_source = pdf_result.read_source
            flags.append("office_converted_to_pdf")
        else:
            text_original = ""
            text_german = None
            read_source = "empty"
            flags.append("office_convert_failed")
    else:
        text_original = ""
        text_german = None
        read_source = "empty"
        flags.append("unsupported_format")

    if content_hash and text_original:
        upsert_ocr_cache(
            db,
            content_hash=content_hash,
            text_original=text_original,
            text_german=text_german,
            source=read_source,
            flags=flags,
            file_name=filename,
            mime_type=mime_type,
        )

    return ReadTextResult(
        text_original=text_original[:20000],
        text_german=(text_german or "")[:20000] or None,
        read_source=read_source,
        cache_hit=False,
        flags=flags,
    )
