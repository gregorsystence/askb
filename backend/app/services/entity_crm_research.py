"""Lightweight CRM enrichment from public web hints (company name, email, location)."""
from __future__ import annotations

import html
import logging
import re
from urllib.parse import quote_plus

import requests

from app.services.customer_notes_format import append_customer_notes_html, format_customer_notes_html, is_technical_note_line

logger = logging.getLogger(__name__)

_TECHNICAL_NOTE_RE = re.compile(
    r"^\s*source=mail_stage\b|^\s*mail_stage_item=|^\[\d{4}-\d{2}-\d{2}[^\]]*\]\s*source=",
    re.I,
)


def is_technical_notes(value: str | None) -> bool:
    raw = str(value or "").strip()
    if not raw:
        return False
    if _TECHNICAL_NOTE_RE.search(raw):
        return True
    for line in raw.splitlines():
        if is_technical_note_line(line):
            return True
    return False


def strip_technical_notes(value: str | None) -> str | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    kept: list[str] = []
    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if is_technical_note_line(stripped) or _TECHNICAL_NOTE_RE.search(stripped):
            continue
        kept.append(stripped)
    return "\n".join(kept).strip() or None


def _domain_from_email(email: str | None) -> str | None:
    text = str(email or "").strip().lower()
    if "@" not in text:
        return None
    domain = text.split("@", 1)[1].strip()
    if not domain or "." not in domain:
        return None
    if domain in {"gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "yahoo.com", "gmx.de", "web.de"}:
        return None
    return domain


def _guess_website(company_name: str | None, email: str | None) -> str | None:
    domain = _domain_from_email(email)
    if domain:
        return f"https://{domain}/"
    name = re.sub(r"[^a-z0-9]+", "", str(company_name or "").lower())
    if len(name) >= 4:
        return f"https://www.{name}.de/"
    return None


def _fetch_url_title(url: str) -> tuple[str | None, str | None]:
    try:
        resp = requests.get(
            url,
            timeout=8,
            headers={"User-Agent": "ASKB-CRM-Research/1.0"},
            allow_redirects=True,
        )
        if resp.status_code >= 400:
            return None, None
        body = resp.text[:120000]
    except Exception as exc:
        logger.info("crm_research_fetch_failed url=%s err=%s", url, exc)
        return None, None
    title_match = re.search(r"<title[^>]*>([^<]+)</title>", body, re.I)
    title = html.unescape(title_match.group(1).strip()) if title_match else None
    desc_match = re.search(r'<meta[^>]+name=["\']description["\'][^>]+content=["\']([^"\']+)["\']', body, re.I)
    description = html.unescape(desc_match.group(1).strip()) if desc_match else None
    return title, description


def _duckduckgo_snippet(query: str) -> str | None:
    try:
        resp = requests.get(
            f"https://html.duckduckgo.com/html/?q={quote_plus(query)}",
            timeout=8,
            headers={"User-Agent": "ASKB-CRM-Research/1.0"},
        )
        if resp.status_code >= 400:
            return None
        body = resp.text[:120000]
    except Exception as exc:
        logger.info("crm_research_ddg_failed query=%s err=%s", query, exc)
        return None
    match = re.search(r'class="result__snippet"[^>]*>(.*?)</(?:a|span|td)>', body, re.I | re.S)
    if not match:
        return None
    snippet = re.sub(r"<[^>]+>", " ", match.group(1))
    snippet = html.unescape(re.sub(r"\s+", " ", snippet)).strip()
    return snippet[:500] if snippet else None


def build_crm_checklist_html(
    *,
    company_name: str | None,
    email: str | None = None,
    city: str | None = None,
    country: str | None = None,
    contact_name: str | None = None,
    position: str | None = None,
) -> str:
    name = str(company_name or "").strip() or "Unbekannt"
    website = _guess_website(name, email)
    title = None
    description = None
    if website:
        title, description = _fetch_url_title(website)
    snippet = _duckduckgo_snippet(f"{name} {city or ''} company".strip())

    parts = [f"<p><strong>CRM-Checkliste:</strong> {html.escape(name)}</p>"]
    if contact_name:
        parts.append(f"<p><strong>Ansprechpartner:</strong> {html.escape(contact_name)}</p>")
    if position:
        parts.append(f"<p><strong>Position:</strong> {html.escape(position)}</p>")
    if email:
        parts.append(f"<p><strong>E-Mail:</strong> {html.escape(email)}</p>")
    location = ", ".join(x for x in [str(city or "").strip(), str(country or "").strip()] if x)
    if location:
        parts.append(f"<p><strong>Standort:</strong> {html.escape(location)}</p>")
    if website:
        safe_url = html.escape(website, quote=True)
        parts.append(f'<p><strong>Website:</strong> <a href="{safe_url}">{html.escape(website)}</a></p>')
    if title:
        parts.append(f"<p><strong>Seitentitel:</strong> {html.escape(title)}</p>")
    if description:
        parts.append(f"<p><strong>Kurzprofil:</strong> {html.escape(description)}</p>")
    if snippet:
        parts.append(f"<p><strong>Recherche-Hinweis:</strong> {html.escape(snippet)}</p>")
    parts.append("<ul>")
    parts.append("<li>Branche und Leistungen verifizieren</li>")
    parts.append("<li>Entscheider und Rechnungsadresse prüfen</li>")
    parts.append("<li>Letzter Kontakt / offene Vorgänge ergänzen</li>")
    parts.append("</ul>")
    return "\n".join(parts)


def enrich_customer_notes(
    existing_notes: str | None,
    *,
    company_name: str,
    email: str | None = None,
    city: str | None = None,
    country: str | None = None,
) -> str:
    cleaned = strip_technical_notes(existing_notes)
    checklist = build_crm_checklist_html(company_name=company_name, email=email, city=city, country=country)
    merged = append_customer_notes_html(cleaned, checklist)
    formatted = format_customer_notes_html(merged)
    return formatted or merged


def enrich_customer_contact_notes(
    existing_notes: str | None,
    *,
    company_name: str,
    contact_name: str | None,
    email: str | None = None,
    position: str | None = None,
    city: str | None = None,
    country: str | None = None,
) -> str:
    cleaned = strip_technical_notes(existing_notes)
    checklist = build_crm_checklist_html(
        company_name=company_name,
        email=email,
        city=city,
        country=country,
        contact_name=contact_name,
        position=position,
    )
    merged = append_customer_notes_html(cleaned, checklist)
    formatted = format_customer_notes_html(merged)
    return formatted or merged


__all__ = [
    "build_crm_checklist_html",
    "enrich_customer_contact_notes",
    "enrich_customer_notes",
    "is_technical_notes",
    "strip_technical_notes",
]
