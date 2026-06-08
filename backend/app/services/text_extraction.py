"""Text extraction and metadata parsing for document imports.

Primary path: GPT-Vision (gpt-4o-mini) reads scanned PDFs page-by-page and
returns a single JSON blob with original polish OCR text, German translation,
and structured metadata. Fallback path uses pypdf text extraction for true
text PDFs.
"""
from __future__ import annotations

import base64
import json
import re
import time
from dataclasses import dataclass, field
from datetime import date
from io import BytesIO
from typing import Any, Iterable

import requests

from app.core.config import get_settings


settings = get_settings()


TYPE_HINTS: list[tuple[str, tuple[str, ...]]] = [
    (
        "a1",
        (
            "formular a1",
            "a1-bescheinigung",
            "a1 bescheinigung",
            "formularz a1",
            "zaświadczenie a1",
            "certificate a1",
        ),
    ),
    ("first_aid_certificate", ("ersthelfer", "first aid", "pierwsza pomoc", "pierwszej pomocy")),
    ("insurance", ("versicherung", "versicherungsbestätigung", "haftpflicht", "ubezpieczenie", "insurance certificate")),
    ("forklift_license", ("staplerschein", "gabelstapler", "forklift", "wozek widlowy")),
    ("lift_platform_license", ("hebebuehne", "hebebühne", "hubarbeitsbühne", "arbeitsbühne", "podest ruchomy")),
    (
        "welder_pass",
        (
            "schweisserpass",
            "schweißerpass",
            "schweißer",
            "schweisser",
            "spawacz",
            "welding certificate",
        ),
    ),
    (
        "tax_certificate",
        (
            "steuerbescheinigung",
            "steuerbescheid",
            "steuerschuldnerschaft",
            "freistellungsbescheinigung",
            "bescheinigung in steuersachen",
            "umsatzsteuer-identifikationsnummer",
            "ust-id",
            "steuer-id",
            "finanzamt",
            "urzad skarbowy",
            "§13b",
            "§ 13b",
        ),
    ),
    ("trade_registration", ("gewerbeanmeldung", "dzialalnosc gospodarcza", "trade registration")),
    ("su_scheine", ("su-schein", "su schein", "subunternehmer schein")),
    ("bank_statement", ("kontoauszug", "kontoauszuege", "bank statement")),
]

ALLOWED_DOC_TYPE_CODES = (
    "a1",
    "first_aid_certificate",
    "insurance",
    "forklift_license",
    "lift_platform_license",
    "welder_pass",
    "tax_certificate",
    "trade_registration",
    "su_scheine",
    "bank_statement",
    "other_proof",
    "construction_plan",
    "other",
)


def _normalize_allowed_codes(codes: Iterable[str] | None) -> list[str]:
    if not codes:
        return list(ALLOWED_DOC_TYPE_CODES)
    out: list[str] = []
    for code in codes:
        value = str(code or "").strip()
        if value and value not in out:
            out.append(value)
    return out or list(ALLOWED_DOC_TYPE_CODES)


def detect_document_type_with_llm(
    *,
    text: str,
    filename: str | None = None,
    sender_email: str | None = None,
    sender_name: str | None = None,
    subject_hint: str | None = None,
    body_hint: str | None = None,
    allowed_codes: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Classify document type and language with explicit JSON contract."""
    blob = str(text or "").strip()
    if not blob or not settings.openai_api_key:
        return {
            "document_type_code": None,
            "language_detected": None,
            "language_label": None,
            "is_invoice": False,
            "confidence": 0.0,
            "alternatives": [],
            "reasoning_short": "no_text_or_api_key",
            "raw": None,
        }
    codes = _normalize_allowed_codes(allowed_codes)
    prompt = (
        "Du bist ein strenger Dokumententyp-Klassifizierer fuer eingehende E-Mail-Anhaenge. "
        "Liefere nur ein JSON Objekt mit diesen Keys: "
        "document_type_code, language_detected, language_label, is_invoice, confidence, alternatives, reasoning_short. "
        "document_type_code muss exakt einer aus allowed_codes sein. "
        "language_detected ist ISO-639-1, language_label der Klartext (z.B. Polish, German, English). "
        "is_invoice true nur wenn es wirklich eine Rechnung/Faktura ist. "
        "confidence als Zahl 0..1. alternatives als max 3 Codes aus allowed_codes. "
        "reasoning_short max 1 kurzer Satz. "
        "Wenn unklar, nimm den wahrscheinlichsten Code mit niedriger confidence."
    )
    payload_text = (
        f"allowed_codes: {codes}\n"
        f"filename: {filename or 'unknown'}\n"
        f"sender_email: {sender_email or ''}\n"
        f"sender_name: {sender_name or ''}\n"
        f"subject_hint: {subject_hint or ''}\n"
        f"body_hint: {body_hint or ''}\n"
        f"text:\n{blob[:14000]}"
    )
    try:
        resp = requests.post(
            "https://api.openai.com/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {settings.openai_api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": settings.openai_model,
                "temperature": 0,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": "Du klassifizierst Dokumenttypen praezise und knapp."},
                    {"role": "user", "content": f"{prompt}\n\n{payload_text}"},
                ],
            },
            timeout=25,
        )
        if resp.status_code >= 400:
            return {
                "document_type_code": None,
                "language_detected": None,
                "language_label": None,
                "is_invoice": False,
                "confidence": 0.0,
                "alternatives": [],
                "reasoning_short": f"openai_{resp.status_code}",
                "raw": {"error": f"openai_{resp.status_code}"},
            }
        ai = json.loads(resp.json()["choices"][0]["message"]["content"])
    except Exception as exc:
        return {
            "document_type_code": None,
            "language_detected": None,
            "language_label": None,
            "is_invoice": False,
            "confidence": 0.0,
            "alternatives": [],
            "reasoning_short": "llm_failed",
            "raw": {"error": str(exc)[:200]},
        }

    doc_code = str(ai.get("document_type_code") or "").strip()
    if doc_code not in codes:
        doc_code = None
    alternatives = [str(x).strip() for x in list(ai.get("alternatives") or []) if str(x).strip() in codes][:3]
    lang_iso = str(ai.get("language_detected") or "").strip().lower() or None
    lang_label = str(ai.get("language_label") or "").strip() or None
    try:
        confidence = max(0.0, min(1.0, float(ai.get("confidence") or 0.0)))
    except Exception:
        confidence = 0.0
    is_invoice = bool(ai.get("is_invoice"))
    if doc_code and "invoice" in doc_code:
        is_invoice = True
    if is_invoice:
        alternatives = [
            alt
            for alt in alternatives
            if alt not in {"contract", "contract_attachment", "purchase_order", "bank_statement"}
        ]
        if doc_code in {"contract", "contract_attachment", "bank_statement"}:
            doc_code = "subcontractor_invoice"
    return {
        "document_type_code": doc_code,
        "language_detected": lang_iso,
        "language_label": lang_label,
        "is_invoice": is_invoice,
        "confidence": confidence,
        "alternatives": alternatives,
        "reasoning_short": str(ai.get("reasoning_short") or "").strip()[:240] or None,
        "raw": ai,
    }


@dataclass
class ExtractedMetadata:
    document_type_code: str | None
    issue_date: date | None
    expiry_date: date | None
    schein_number: str | None
    contractor_hint: str | None
    confidence: float
    alternatives: list[str]
    flags: list[str]
    text_preview: str


@dataclass
class VisionResult:
    """Combined result of a GPT-Vision call on a scanned PDF."""

    ocr_text_polish: str = ""
    translation_de: str = ""
    metadata: ExtractedMetadata | None = None
    raw_json: dict[str, Any] | None = None
    page_count: int = 0
    used_fallback: bool = False
    error: str | None = None
    derived_contact: dict[str, Any] | None = None
    derived_contact_flags: list[str] = field(default_factory=list)


def proper_case_words(value: str | None, max_length: int = 512) -> str | None:
    """Rough title-case for German/Polish free text from OCR."""
    if not value or not str(value).strip():
        return None
    s = " ".join(str(value).strip().split())
    if len(s) > max_length:
        s = s[:max_length]
    parts: list[str] = []
    for word in re.split(r"(\s+|[-/])", s):
        if not word or re.fullmatch(r"\s+", word) or word in "-/":
            parts.append(word)
        elif word.isdigit() or re.fullmatch(r"\d+[A-Za-z]", word):
            parts.append(word)
        elif len(word) <= 3 and word.isupper():
            parts.append(word.upper())
        else:
            parts.append(word[:1].upper() + word[1:].lower() if len(word) > 1 else word.upper())
    out = "".join(parts)
    return out if out.strip() else None


def derived_contact_from_vision_json(data: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Normalize optional address/contact fields returned by Vision JSON."""
    flags: list[str] = []
    payload: dict[str, Any] = {}
    addr = data.get("address_candidate")
    if isinstance(addr, dict):
        street = addr.get("street")
        hn = addr.get("house_no")
        plz = addr.get("postal_code")
        city = addr.get("city")
        country = addr.get("country")
        combo: dict[str, Any] = {}
        if street:
            combo["street"] = proper_case_words(str(street))
        if hn:
            combo["house_number"] = str(hn).strip()[:32]
        if plz:
            combo["postal_code"] = str(plz).strip().replace(" ", "")[:16]
        if city:
            combo["city"] = proper_case_words(str(city))
        if country:
            combo["country"] = proper_case_words(str(country))
        if combo:
            flags.append("address_found")
            payload["address"] = combo
    phone = data.get("phone_candidate")
    if phone and str(phone).strip():
        flags.append("phone_found")
        payload["phone"] = str(phone).strip()[:64]
    email = data.get("email_candidate")
    if email and str(email).strip() and "@" in str(email):
        flags.append("email_found")
        payload["email"] = str(email).strip().lower()[:255]
    nip = data.get("nip_candidate")
    if nip and str(nip).strip():
        flags.append("nip_found")
        payload["tax_id_pl_nip"] = str(nip).strip().replace(" ", "").replace("-", "")[:32]
    return payload, flags


def _parse_date(value: str | None) -> date | None:
    if not value:
        return None
    value = value.strip()
    if not value:
        return None
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d-%m-%Y", "%Y/%m/%d", "%d/%m/%Y"):
        try:
            from datetime import datetime

            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    return None


def extract_text_from_pdf_bytes(pdf_bytes: bytes) -> str:
    """Try to read embedded text from a PDF. Returns empty string on image-only PDFs."""
    try:
        import pypdf  # type: ignore
    except Exception:
        return ""

    try:
        reader = pypdf.PdfReader(BytesIO(pdf_bytes))
        chunks = []
        for page in reader.pages:
            chunks.append(page.extract_text() or "")
        return "\n".join(chunks).strip()
    except Exception:
        return ""


def pdf_to_images(pdf_bytes: bytes, dpi: int = 180, max_pages: int = 6) -> list[bytes]:
    """Render PDF pages to PNG byte strings (limited to max_pages for cost control)."""
    try:
        from pdf2image import convert_from_bytes  # type: ignore
    except Exception:
        return []
    try:
        images = convert_from_bytes(pdf_bytes, dpi=dpi, fmt="png")
    except Exception:
        return []
    out: list[bytes] = []
    for img in images[:max_pages]:
        buf = BytesIO()
        img.save(buf, format="PNG")
        out.append(buf.getvalue())
    return out


def _is_pdf_payload(payload: bytes) -> bool:
    head = payload[:8].lstrip()
    return head.startswith(b"%PDF")


def _is_raster_image_payload(payload: bytes) -> bool:
    if len(payload) < 12:
        return False
    if payload[:3] == b"\xff\xd8\xff":
        return True
    if payload[:8] == b"\x89PNG\r\n\x1a\n":
        return True
    if payload[:6] in {b"GIF87a", b"GIF89a"}:
        return True
    if payload[:4] == b"RIFF" and payload[8:12] == b"WEBP":
        return True
    return False


def raster_image_bytes_to_pages(image_bytes: bytes, *, max_pages: int = 6) -> list[bytes]:
    try:
        from PIL import Image  # type: ignore
    except Exception:
        return []
    try:
        img = Image.open(BytesIO(image_bytes))
        if img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        buf = BytesIO()
        img.save(buf, format="PNG")
        return [buf.getvalue()][:max_pages]
    except Exception:
        return []


def document_bytes_to_vision_pages(payload: bytes, *, dpi: int = 180, max_pages: int = 6) -> list[bytes]:
    """Render PDF or raster image bytes to PNG page payloads for GPT-Vision."""
    if _is_pdf_payload(payload):
        pages = pdf_to_images(payload, dpi=dpi, max_pages=max_pages)
        if pages:
            return pages
    if _is_raster_image_payload(payload):
        return raster_image_bytes_to_pages(payload, max_pages=max_pages)
    return []


def _build_data_url(png_bytes: bytes) -> str:
    return "data:image/png;base64," + base64.b64encode(png_bytes).decode("ascii")


def _heuristic_extract(text: str, filename: str, contractor_hint: str | None) -> ExtractedMetadata:
    from app.services.matchers.classification_validate import (
        infer_classification_from_text,
        validate_classification_candidate,
    )

    hay = f"{filename}\n{text}".lower()
    alternatives: list[str] = []
    best: str | None = None
    best_hits: list[str] = []
    for code, keys in TYPE_HINTS:
        hits = [k for k in keys if k in hay]
        if hits:
            alternatives.append(code)
            if not best or len(hits) > len(best_hits):
                best = code
                best_hits = hits

    if best:
        validated, _reasons = validate_classification_candidate(best, text=hay, matched_terms=best_hits)
        best = validated
    if not best:
        best = infer_classification_from_text(hay)

    date_matches = re.findall(r"\b(\d{2}[.\-]\d{2}[.\-]\d{4}|\d{4}-\d{2}-\d{2})\b", hay)
    issue = _parse_date(date_matches[0]) if date_matches else None
    expiry = _parse_date(date_matches[1]) if len(date_matches) > 1 else None

    ref_match = re.search(r"(nr|no|numer|schein)[\s:._-]*([A-Z0-9/\-]{5,})", hay, flags=re.I)
    ref = ref_match.group(2).strip() if ref_match else None

    flags: list[str] = []
    confidence = 0.4
    if best:
        confidence += 0.3
    else:
        flags.append("unresolved_document_type")
    if not expiry:
        flags.append("missing_expiry")
    if not ref:
        flags.append("missing_reference")
    if confidence < 0.7:
        flags.append("low_confidence")

    return ExtractedMetadata(
        document_type_code=best,
        issue_date=issue,
        expiry_date=expiry,
        schein_number=ref,
        contractor_hint=contractor_hint,
        confidence=min(confidence, 0.99),
        alternatives=alternatives,
        flags=flags,
        text_preview=text[:1200],
    )


VISION_SYSTEM_PROMPT = (
    "Du bist ein praeziser Dokumentenparser fuer eingescannte Bescheinigungen "
    "und technische Plaene (haeufig polnisch, manchmal deutsch oder englisch). "
    "Du erhaeltst eine oder mehrere Bildseiten eines einzigen Dokuments. "
    "Antworte ausschliesslich als JSON-Objekt mit den Keys: "
    "ocr_text_polish (string: vollstaendiger Originaltext in der Originalsprache), "
    "translation_de (string: vollstaendige Uebersetzung ins Deutsche), "
    "document_type_code (string, einer von "
    "a1, first_aid_certificate, insurance, tax_certificate, forklift_license, lift_platform_license, "
    "welder_pass, other_proof, construction_plan, other), "
    "issue_date (string YYYY-MM-DD oder null), "
    "expiry_date (string YYYY-MM-DD oder null), "
    "schein_number (string oder null), "
    "contractor_name (string oder null), "
    "confidence (float 0..1), "
    "flags (array of strings), "
    "address_candidate (object mit keys street, house_no, postal_code, city, country — jeweils string oder null), "
    "phone_candidate (string oder null), "
    "email_candidate (string oder null), "
    "nip_candidate (string oder null, polnische NIP/Steuernummer), "
    "plan_title_block (object oder null — nur fuer construction_plan: "
    "keys project_name, drawing_number, sheet_number, revision, scale, date, author — jeweils string oder null). "
    "Fuer Bauplaene und technische Zeichnungen: "
    "Extrahiere den kompletten Schriftfeld-/Titelblock (projekt, massstab, blattnummer, zeichnungsnummer). "
    "Suche nach Massstabsangaben wie '1:50', '1:100', '1:200', 'skala 1:', 'm 1:'. "
    "Erkenne polnische Titelblockfelder: 'nazwa projektu', 'skala', 'nr rysunku', 'data', 'opracowal'. "
    "Erkenne deutsche Titelblockfelder: 'projekt', 'massstab', 'zeichnungsnummer', 'blatt', 'datum', 'erstellt'."
)


def _vision_request(
    pages_png: list[bytes],
    filename: str,
    contractor_hint: str | None,
) -> dict[str, Any] | None:
    if not settings.openai_api_key or not pages_png:
        return None

    user_text = (
        f"Dateiname: {filename}\n"
        f"Erwarteter Contractor: {contractor_hint or 'unbekannt'}\n"
        "Lies das Dokument vollstaendig aus. ocr_text_polish enthaelt den Originaltext "
        "in der Originalsprache (Polnisch falls polnisch, sonst die Originalsprache). "
        "translation_de ist die Volluebersetzung ins Deutsche. "
        "document_type_code waehle gewissenhaft aus der erlaubten Liste. "
        "Alle Datumsfelder normalisiert als YYYY-MM-DD. "
        "Wenn im Dokument eine Wohn-/Geschaeftsadresse im Sinne eines Melde-/Kontaktdatums erkennbar ist, fuell address_candidate aus. "
        "Wenn das Dokument ein Bauplan oder eine technische Zeichnung ist (document_type_code=construction_plan), "
        "fuell plan_title_block mit allen erkennbaren Schriftfeld-Daten aus (massstab, zeichnungsnummer, blattnummer, projektname). "
        "Antworte als JSON-Objekt ohne weitere Erklaerungen."
    )

    content: list[dict[str, Any]] = [{"type": "text", "text": user_text}]
    for png in pages_png:
        content.append(
            {
                "type": "image_url",
                "image_url": {"url": _build_data_url(png), "detail": "high"},
            }
        )

    try:
        backoff_seconds = (0, 2, 8, 32)
        last_error: str | None = None
        for attempt, delay in enumerate(backoff_seconds):
            if delay:
                time.sleep(delay)
            resp = requests.post(
                "https://api.openai.com/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {settings.openai_api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": settings.openai_model,
                    "temperature": 0,
                    "response_format": {"type": "json_object"},
                    "messages": [
                        {"role": "system", "content": VISION_SYSTEM_PROMPT},
                        {"role": "user", "content": content},
                    ],
                },
                timeout=90,
            )
            if resp.status_code == 429 and attempt < len(backoff_seconds) - 1:
                last_error = f"OpenAI {resp.status_code}: {resp.text[:500]}"
                continue
            if resp.status_code >= 400:
                retryable = resp.status_code == 429
                return {
                    "_error": f"OpenAI {resp.status_code}: {resp.text[:500]}",
                    "_retryable": retryable,
                }
            payload = resp.json()
            raw_content = payload["choices"][0]["message"]["content"]
            try:
                return json.loads(raw_content)
            except json.JSONDecodeError:
                return {"_error": f"Vision returned non-JSON: {raw_content[:500]}"}
        if last_error:
            return {"_error": last_error, "_retryable": True}
        return {"_error": "Vision request failed after retries", "_retryable": True}
    except Exception as exc:
        return {"_error": f"Vision request failed: {exc}"}


def _vision_json_to_metadata(
    data: dict[str, Any],
    contractor_hint: str | None,
) -> ExtractedMetadata:
    code = data.get("document_type_code")
    if code not in ALLOWED_DOC_TYPE_CODES:
        code = "other_proof" if code else None
    flags = list(data.get("flags") or [])
    if not code:
        flags.append("unresolved_document_type")
    if code not in {"tax_certificate"} and not data.get("expiry_date"):
        flags.append("missing_expiry")
    if code not in {"tax_certificate", "first_aid_certificate"} and not data.get("schein_number"):
        flags.append("missing_reference")
    try:
        confidence = float(data.get("confidence") or 0.5)
    except (TypeError, ValueError):
        confidence = 0.5
    if confidence < 0.7:
        flags.append("low_confidence")

    text_preview = (data.get("ocr_text_polish") or "")[:1200]
    return ExtractedMetadata(
        document_type_code=code,
        issue_date=_parse_date(data.get("issue_date")),
        expiry_date=_parse_date(data.get("expiry_date")),
        schein_number=data.get("schein_number"),
        contractor_hint=data.get("contractor_name") or contractor_hint,
        confidence=confidence,
        alternatives=[],
        flags=flags,
        text_preview=text_preview,
    )


def vision_ocr_and_extract(
    pdf_bytes: bytes,
    filename: str,
    contractor_hint: str | None = None,
) -> VisionResult:
    """Run GPT-Vision on a scanned PDF. Falls back to pypdf text extraction.

    Returns a VisionResult with original text, German translation and metadata.
    """
    pages = document_bytes_to_vision_pages(pdf_bytes, dpi=180, max_pages=6)
    if pages and settings.openai_api_key:
        data = _vision_request(pages, filename, contractor_hint)
        if data and "_error" not in data:
            meta = _vision_json_to_metadata(data, contractor_hint)
            d_payload, d_flags = derived_contact_from_vision_json(data)
            return VisionResult(
                ocr_text_polish=str(data.get("ocr_text_polish") or "")[:50000],
                translation_de=str(data.get("translation_de") or "")[:50000],
                metadata=meta,
                raw_json=data,
                page_count=len(pages),
                used_fallback=False,
                error=None,
                derived_contact=d_payload or None,
                derived_contact_flags=d_flags,
            )
        error = data.get("_error") if isinstance(data, dict) else "vision_failed"
        # Fall through to fallback
    else:
        error = "no_pages_or_no_api_key"

    fallback_text = extract_text_from_pdf_bytes(pdf_bytes) if _is_pdf_payload(pdf_bytes) else ""
    meta = _heuristic_extract(fallback_text, filename, contractor_hint)
    return VisionResult(
        ocr_text_polish=fallback_text[:50000],
        translation_de="",
        metadata=meta,
        raw_json=None,
        page_count=len(pages),
        used_fallback=True,
        error=error,
    )


def extract_metadata(
    text: str,
    filename: str,
    contractor_hint: str | None = None,
) -> ExtractedMetadata:
    """Legacy text-only metadata path. Used only when no PDF bytes are available."""
    heuristic = _heuristic_extract(text, filename, contractor_hint)
    if not settings.openai_api_key or not text.strip():
        return heuristic
    prompt = (
        "Extrahiere strukturiert aus Dokumenttext Felder als JSON mit Keys: "
        "document_type_code, issue_date, expiry_date, schein_number, contractor_hint, confidence, alternatives, flags. "
        "document_type_code nur aus "
        "[a1,first_aid_certificate,insurance,tax_certificate,forklift_license,lift_platform_license,welder_pass,"
        "trade_registration,su_scheine,bank_statement,other_proof,other]. "
        "Datum im Format YYYY-MM-DD. confidence 0..1.\n"
        f"Dateiname: {filename}\n"
        f"Contractor-Hinweis: {contractor_hint or ''}\n"
        f"Text:\n{text[:14000]}"
    )
    try:
        resp = requests.post(
            "https://api.openai.com/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {settings.openai_api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": settings.openai_model,
                "temperature": 0,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": "Du bist ein praeziser Dokumentenparser."},
                    {"role": "user", "content": prompt},
                ],
            },
            timeout=90,
        )
        if resp.status_code >= 400:
            return heuristic
        payload = resp.json()
        ai = json.loads(payload["choices"][0]["message"]["content"])
    except Exception:
        return heuristic

    return ExtractedMetadata(
        document_type_code=ai.get("document_type_code") or heuristic.document_type_code,
        issue_date=_parse_date(ai.get("issue_date")) or heuristic.issue_date,
        expiry_date=_parse_date(ai.get("expiry_date")) or heuristic.expiry_date,
        schein_number=ai.get("schein_number") or heuristic.schein_number,
        contractor_hint=ai.get("contractor_hint") or heuristic.contractor_hint,
        confidence=float(ai.get("confidence") or heuristic.confidence),
        alternatives=list(ai.get("alternatives") or heuristic.alternatives),
        flags=list(ai.get("flags") or heuristic.flags),
        text_preview=heuristic.text_preview,
    )


def translate_to_german(text: str, max_input: int = 50_000, chunk_size: int = 25_000) -> str | None:
    """Translate text to German using GPT.

    Large inputs are split into ~25k-char chunks and translated sequentially so that
    no single request exceeds GPT context limits and Polish multi-page documents are
    fully translated (previous 6k hard cap silently discarded the remainder).
    """
    if not text or not text.strip() or not settings.openai_api_key:
        return None

    blob = text[:max_input]
    chunks = [blob[i : i + chunk_size] for i in range(0, len(blob), chunk_size)]
    parts: list[str] = []

    for chunk in chunks:
        if not chunk.strip():
            continue
        try:
            resp = requests.post(
                "https://api.openai.com/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {settings.openai_api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": settings.openai_model,
                    "temperature": 0.1,
                    "messages": [
                        {
                            "role": "system",
                            "content": "Du bist ein praezise arbeitender Uebersetzer fuer Behoerdendokumente.",
                        },
                        {
                            "role": "user",
                            "content": f"Uebersetze vollstaendig ins Deutsche:\n{chunk}",
                        },
                    ],
                },
                timeout=120,
            )
            if resp.status_code >= 400:
                continue
            payload = resp.json()
            part = (payload["choices"][0]["message"]["content"] or "").strip()
            if part:
                parts.append(part)
        except Exception:
            continue

    return "\n".join(parts) or None
