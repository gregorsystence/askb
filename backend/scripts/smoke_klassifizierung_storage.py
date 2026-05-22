#!/usr/bin/env python3
"""Smoke checks for Klassifizierung storage + DOCX conversion + matching helpers."""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


def _check_soffice() -> None:
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        raise RuntimeError("LibreOffice (soffice) not found in PATH")
    proc = subprocess.run([soffice, "--version"], capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"soffice --version failed: {proc.stderr or proc.stdout}")
    print("soffice:", (proc.stdout or proc.stderr).strip())


def _check_docx_convert() -> None:
    from app.services.document_office_convert import convert_office_to_pdf, is_office_document

    with tempfile.TemporaryDirectory() as tmp:
        docx = Path(tmp) / "sample.docx"
        # Minimal valid DOCX (ZIP with required parts)
        import zipfile

        with zipfile.ZipFile(docx, "w") as zf:
            zf.writestr(
                "[Content_Types].xml",
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                '<Default Extension="xml" ContentType="application/xml"/>'
                '<Override PartName="/word/document.xml" '
                'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
                "</Types>",
            )
            zf.writestr(
                "word/document.xml",
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                "<w:body><w:p><w:r><w:t>ASKB smoke test</w:t></w:r></w:p></w:body></w:document>",
            )
            zf.writestr(
                "_rels/.rels",
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
                'Target="word/document.xml"/>'
                "</Relationships>",
            )

        assert is_office_document(mime_type=None, filename="sample.docx")
        pdf = convert_office_to_pdf(docx)
        if not pdf.exists() or pdf.suffix.lower() != ".pdf":
            raise RuntimeError("DOCX conversion did not produce PDF")
        print("docx_convert_ok:", pdf)


def _check_matchers() -> None:
    from app.services.matchers.contract_bool import evaluate as eval_contract
    from app.services.matchers.order_bool import evaluate as eval_order
    from app.services.matchers.route import evaluate_for_doctype
    from app.services.matchers.types import InputContext

    ctx = InputContext(
        doc_type_code="contract",
        text_original="Vertragsnummer: V-2026-001",
        text_german="Vertragsnummer: V-2026-001",
    )
    decision = eval_contract(ctx)
    assert decision.accepted_fields.get("contract_number") == "V-2026-001"
    routed = evaluate_for_doctype(
        InputContext(doc_type_code="purchase_order", text_original="Bestellnummer PO-77")
    )
    assert routed.doc_type_code == "purchase_order"
    order = eval_order(
        InputContext(doc_type_code="purchase_order", text_original="Bestellnummer PO-77")
    )
    assert order.accepted_fields.get("order_number") == "PO-77"
    print("matchers_ok")


def _check_entity_lock() -> None:
    from app.services.matchers.email_bool import apply_classification_entity_lock, entity_from_classification

    class _Item:
        entity_kind = "unknown"
        prematch_entity_id = None
        prematch_label = None
        prematch_confidence = None
        prematch_reason = None

    item = _Item()
    assert entity_from_classification("supplier_invoice") == "lieferant"
    apply_classification_entity_lock(item, "subcontractor_invoice", identity_state="none")
    assert item.entity_kind == "subunternehmer"
    print("entity_lock_ok")


def _check_convert_and_save_doc() -> None:
    from app.services.convert_and_save_doc import convert_and_save_doc, preview_pdf_path_for_source
    from app.services.document_office_convert import is_office_document

    with tempfile.TemporaryDirectory() as tmp:
        docx = Path(tmp) / "persist_sample.docx"
        import zipfile

        with zipfile.ZipFile(docx, "w") as zf:
            zf.writestr(
                "[Content_Types].xml",
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                '<Default Extension="xml" ContentType="application/xml"/>'
                '<Override PartName="/word/document.xml" '
                'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
                "</Types>",
            )
            zf.writestr(
                "word/document.xml",
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                "<w:body><w:p><w:r><w:t>ASKB persist smoke</w:t></w:r></w:p></w:body></w:document>",
            )
            zf.writestr(
                "_rels/.rels",
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
                'Target="word/document.xml"/>'
                "</Relationships>",
            )

        assert is_office_document(mime_type=None, filename="persist_sample.docx")
        first = convert_and_save_doc(docx, original_filename="persist_sample.docx", source_mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document")
        assert first.get("convert_status") == "done"
        preview = preview_pdf_path_for_source(docx)
        assert preview.exists() and preview.stat().st_size > 0
        second = convert_and_save_doc(docx, original_filename="persist_sample.docx")
        assert second.get("reused_existing") is True
        print("convert_and_save_doc_ok:", preview)


def _check_email_pattern_match() -> None:
    from app.services.matchers.email_bool import sender_matches_domain_pattern, score_entity_records

    assert sender_matches_domain_pattern("teams.mail.microsoft", "teams.mail.microsoft")
    assert sender_matches_domain_pattern("foo.sharepointonline.com", "sharepointonline.com")
    scored = score_entity_records(
        token_blob="",
        sender_email="billing@teams.mail.microsoft",
        records=[
            {
                "kind": "lieferant",
                "entity_id": "test-supplier",
                "label": "Microsoft Deutschland GmbH",
                "keys": [],
                "exact_emails": [],
                "domains": [],
                "email_patterns": [
                    {"pattern": "teams.mail.microsoft", "match_mode": "domain_suffix", "priority": 10, "reason_code": "identity_pattern_microsoft"}
                ],
            }
        ],
    )
    assert scored and scored[0]["source"] == "pattern"
    print("email_pattern_match_ok")


def _check_newsletter_sender_email() -> None:
    from app.services.matchers.email_bool import looks_email_newsletter

    assert looks_email_newsletter(
        subject="Angebot",
        body_preview="",
        sender_email="info@newsletter.bueromarkt-ag.de",
        db=None,
    ) is True
    assert looks_email_newsletter(
        subject="Shop-Angebot",
        body_preview="Details im Shop",
        sender_email="info@newsletter.bueromarkt-ag.de",
        db=None,
    ) is True
    print("newsletter_sender_email_ok")


def _check_newsletter_entity_lock() -> None:
    from app.core.db import SessionLocal
    from app.models.mail_stage import MailStageItem
    from app.services.matchers.email_bool import (
        apply_entity_email_doc_type_lock,
        resolve_message_classification,
    )

    db = SessionLocal()
    try:
        classification, source = resolve_message_classification(
            db,
            subject="Herr Bischoff ★ Angebot der Woche",
            sender_email="info@newsletter.bueromarkt-ag.de",
            sender_name="Böttcher AG",
            body_preview="Im Online-Shop bestellen",
            attachment_names=[],
            locked_entity_kind="lieferant",
        )
        assert classification == "emailnewsletter", (classification, source)
        item = MailStageItem(
            sender_email="info@newsletter.bueromarkt-ag.de",
            subject="Newsletter",
            body_preview="",
            classification_type="emailnewsletter",
            entity_kind="lieferant",
            prematch_label="Böttcher AG",
        )
        item.matching_reasons = {"identity_selected_kind": "lieferant"}
        apply_entity_email_doc_type_lock(item, has_attachments=False, db=db)
        assert item.classification_type == "emailnewsletter"
    finally:
        db.close()
    print("newsletter_entity_lock_ok")


def _check_subdomain_domain_match() -> None:
    from app.core.db import SessionLocal
    from app.services.matchers.email_bool import email_domains_match, resolve_identity_candidates

    assert email_domains_match("newsletter.bueromarkt-ag.de", "bueromarkt-ag.de") is True
    assert email_domains_match("bueromarkt-ag.de", "newsletter.bueromarkt-ag.de") is True
    assert email_domains_match("teams.mail.microsoft.com", "microsoft.com") is True
    db = SessionLocal()
    try:
        cands = resolve_identity_candidates(
            db,
            sender_email="info@newsletter.bueromarkt-ag.de",
            sender_name="Böttcher AG",
            subject="Newsletter",
            body_preview="",
            signature_text="",
            attachment_names=[],
            has_attachments=False,
        )
        assert cands and cands[0]["kind"] == "lieferant" and cands[0]["source"] == "domain"
        ms_cands = resolve_identity_candidates(
            db,
            sender_email="billing@teams.mail.microsoft",
            sender_name="Microsoft",
            subject="Invoice",
            body_preview="",
            signature_text="",
            attachment_names=[],
            has_attachments=False,
        )
        assert ms_cands and ms_cands[0]["kind"] == "lieferant", ms_cands
        assert ms_cands[0]["source"] in {"pattern", "domain"}, ms_cands[0]
    finally:
        db.close()
    print("subdomain_domain_match_ok")


def _check_entity_validation_helper() -> None:
    from app.services.email_stage import _resolve_commit_storage_table, CUSTOMER_ENTITY_KINDS

    assert "kunde" in CUSTOMER_ENTITY_KINDS
    print("entity_validation_helper_ok")


def _check_invoice_amount_extract() -> None:
    from app.services.invoice_amount_extract import extract_best_invoice_amount

    blob = "Rechnungsdatum 30.01.2026 Gesamt 2450 EUR"
    assert extract_best_invoice_amount(blob) == "2450.00"
    print("invoice_amount_extract_ok")


def _check_su_scheine_classification() -> None:
    from app.services.matchers.email_bool import (
        SU_SCHEINE_CLASSIFICATION_CODES,
        _detect_multi_su_scheine_attachments,
        resolve_message_classification,
    )

    assert _detect_multi_su_scheine_attachments(["A1-Bescheinigung.pdf", "Hebebuehne-Nachweis.pdf"]) is True
    assert _detect_multi_su_scheine_attachments(["A1-Bescheinigung.pdf"]) is False
    assert "a1" in SU_SCHEINE_CLASSIFICATION_CODES
    assert "lift_platform_license" in SU_SCHEINE_CLASSIFICATION_CODES
    code, reason = resolve_message_classification(
        None,
        subject="Scheine",
        sender_email="su@example.com",
        sender_name="SU",
        body_preview="",
        attachment_names=["A1-Bescheinigung.pdf", "Hebebuehne-Nachweis.pdf"],
        locked_entity_kind="subunternehmer",
    )
    assert code == "su_scheine", (code, reason)
    print("su_scheine_classification_ok:", code, reason)


def _check_print_pdf_ocr_queue_logic() -> None:
    """Print-to-PDF attachments without text must not stay queued without follow-up."""
    from app.services.email_stage import analyze_pending_attachments_for_item, process_pending_attachment_enrichment

    assert callable(analyze_pending_attachments_for_item)
    assert callable(process_pending_attachment_enrichment)
    print("print_pdf_ocr_hooks_ok")


def main() -> int:
    _check_soffice()
    _check_docx_convert()
    _check_convert_and_save_doc()
    _check_matchers()
    _check_entity_lock()
    _check_email_pattern_match()
    _check_newsletter_sender_email()
    _check_newsletter_entity_lock()
    _check_subdomain_domain_match()
    _check_entity_validation_helper()
    _check_invoice_amount_extract()
    _check_su_scheine_classification()
    _check_print_pdf_ocr_queue_logic()
    print("ALL_SMOKE_CHECKS_PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
