"""Guard checks for Mail-Stage best-practice invariants.

This script enforces the mailstage-master-konsolidiert Stage-1 SoT contract
and the doc-type-module policy. It fails (exit 2) if any violation is found.

It mixes:
- Database invariants: textlayer/vision exclusivity, archived-leak in stage,
  finalize-contract completeness, classification overrides.
- Static source contract assertions (acceptance gates G1..G6): list API
  membership purity, no run_id persistence in the frontend, ingest discipline,
  file-route fault isolation.
"""
from __future__ import annotations

import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import exists, select

from app.core.db import SessionLocal
from app.models.documents_email import DocumentsEmail
from app.models.mail_stage import MailStageAttachment
from app.models.mail_stage import MailStageItem


def main() -> None:
    db = SessionLocal()
    try:
        rows = db.execute(
            select(MailStageAttachment).where(MailStageAttachment.deleted_at.is_(None))
        ).scalars().all()
        violations = {
            "textlayer_and_vision": [],
            "done_without_text": [],
            "text_ready_but_needs_text_extraction": [],
            "llm_direct_override_conflict": [],
            "stage_ready_without_finalize_contract": [],
            "archived_leak_in_stage": [],
            "contract_checks_failed": [],
        }
        for row in rows:
            features = dict(row.extracted_features or {})
            flags = [str(x) for x in list(features.get("analysis_flags") or [])]
            text_ready = bool(str(features.get("invoices_text_original") or row.ocr_text or "").strip() or str(features.get("invoice_text_german") or features.get("translation_text_de") or "").strip())
            if "pdf_textlayer_detected" in flags and "vision_attempted" in flags:
                violations["textlayer_and_vision"].append(str(row.id))
            name_low = str(row.attachment_name or "").lower()
            mime_low = str(row.mime_type or "").lower()
            features_class = str(features.get("classification_hint") or row.extracted_classification or "").lower()
            invoice_like = any(token in f"{name_low} {features_class}" for token in ("rechnung", "invoice", "faktura", "supplier_invoice", "subcontractor_invoice"))
            if str(row.ocr_status or "") == "done" and not text_ready and invoice_like:
                violations["done_without_text"].append(str(row.id))
            contract = {}
            if isinstance(features.get("pipeline_state"), dict):
                contract = dict(features.get("pipeline_state", {}).get("contract") or {})
            if text_ready and bool(contract.get("needs_text_extraction")):
                violations["text_ready_but_needs_text_extraction"].append(str(row.id))
            heuristic_cls = str(features.get("classification_hint_heuristic") or "").strip()
            llm_cls = str(features.get("classification_hint_llm_proposal") or "").strip()
            final_cls = str(features.get("classification_hint") or row.extracted_classification or "").strip()
            cls_source = str(features.get("classification_source") or "").strip()
            if (
                cls_source == "llm_proposal_fallback"
                and heuristic_cls not in {"", "other", "other_proof"}
                and llm_cls
                and llm_cls != heuristic_cls
                and final_cls == llm_cls
            ):
                violations["llm_direct_override_conflict"].append(str(row.id))
            if final_cls in {"subcontractor_invoice", "supplier_invoice"}:
                invoice_preview = dict(features.get("invoice_preview_cached") or {})
                finalize_contract = dict(invoice_preview.get("finalize_contract") or {})
                if (
                    invoice_preview
                    and contract.get("analysis_status") == "ready"
                    and bool(contract.get("classification_ready"))
                    and not bool(contract.get("needs_classification"))
                    and not bool(finalize_contract.get("finalize_contract_complete"))
                ):
                    violations["stage_ready_without_finalize_contract"].append(str(row.id))

        leaked_items = db.execute(
            select(MailStageItem.id).where(
                MailStageItem.deleted_at.is_(None),
                MailStageItem.processing_state == "staged",
                exists(
                    select(DocumentsEmail.id).where(
                        DocumentsEmail.mailbox == MailStageItem.mailbox,
                        DocumentsEmail.message_id_o365 == MailStageItem.message_id,
                        DocumentsEmail.deleted_at.is_(None),
                        DocumentsEmail.processing_state.in_(["matched_confirmed", "committed"]),
                    )
                ),
            )
        ).scalars().all()
        violations["archived_leak_in_stage"] = [str(x) for x in leaked_items]

        root = Path(__file__).resolve().parents[2]

        # Markers that MUST be present in source (existence checks).
        present_targets = {
            "routing_resolver_missing": (
                root / "backend/app/services/email_stage.py",
                "_resolve_document_type_storage_table",
            ),
            "stage_file_fallback_missing_localfirst_repair": (
                root / "backend/app/api/routes/mail_stage.py",
                "ensure_stage_attachment_file_available",
            ),
            "stage1_sot_contract_marker_missing": (
                root / "backend/app/services/email_stage.py",
                "MEMBERSHIP CONTRACT",
            ),
            "ocr_policy_gate_missing": (
                root / "backend/app/services/classification_read_pdf.py",
                "read_pdf_for_classification",
            ),
        }
        for key, (path, marker) in present_targets.items():
            try:
                content = path.read_text(encoding="utf-8")
            except Exception:
                content = ""
            if marker not in content:
                violations["contract_checks_failed"].append(key)

        # Markers that MUST NOT be present anywhere (forbidden re-introductions).
        # G2: frontend may not persist runId across reloads for the list.
        forbidden_targets = {
            "g2_frontend_runid_persistence_reintroduced": (
                root / "frontend/src/pages/EmailImportWizardPage.jsx",
                re.compile(r"RUN_ID_STORAGE_KEY"),
            ),
            "g2_frontend_runid_localstorage_reintroduced": (
                root / "frontend/src/pages/EmailImportWizardPage.jsx",
                re.compile(r"localStorage\.setItem\(\s*['\"]mailstage\.lastRunId"),
            ),
        }
        for key, (path, pattern) in forbidden_targets.items():
            try:
                content = path.read_text(encoding="utf-8")
            except Exception:
                content = ""
            if pattern.search(content):
                violations["contract_checks_failed"].append(key)

        # G1: list_stage_items must not apply processing_state/run_id/matching_status
        # as membership WHERE clauses. We assert by inspecting the function body.
        es_path = root / "backend/app/services/email_stage.py"
        try:
            es_src = es_path.read_text(encoding="utf-8")
        except Exception:
            es_src = ""
        list_fn_match = re.search(
            r"def list_stage_items\([^)]*\) -> list\[MailStageItem\]:(.*?)def\s+update_stage_item\(",
            es_src,
            re.DOTALL,
        )
        if list_fn_match:
            body = list_fn_match.group(1)
            forbidden_where_patterns = [
                ("g1_list_where_processing_state",
                 r"stmt\s*=\s*stmt\.where\([^)]*MailStageItem\.processing_state"),
                ("g1_list_where_matching_status",
                 r"stmt\s*=\s*stmt\.where\([^)]*MailStageItem\.matching_status"),
            ]
            for key, pat in forbidden_where_patterns:
                if re.search(pat, body):
                    violations["contract_checks_failed"].append(key)
            # G1: ready_only must not be applied as final filter step.
            if re.search(r"if\s+ready_only\s*:", body):
                violations["contract_checks_failed"].append("g1_list_ready_only_applied")
        else:
            violations["contract_checks_failed"].append("g1_list_stage_items_not_found")

        # G3: ingest must not hard-delete stage items as a side effect.
        if re.search(r"if\s+already_archived\s*:\s*\n\s*if\s+existing\s+is\s+not\s+None\s*:\s*\n\s*db\.delete\(existing\)", es_src):
            violations["contract_checks_failed"].append("g3_ingest_hard_delete_existing")

        # G5/G6: schema self-heal must still be wired into list_stage_items
        # and the attachment_file route; absence indicates regression.
        if "ensure_mail_stage_attachments_schema(db)" not in es_src:
            violations["contract_checks_failed"].append("g5_schema_selfheal_missing")
        ms_route_path = root / "backend/app/api/routes/mail_stage.py"
        try:
            ms_src = ms_route_path.read_text(encoding="utf-8")
        except Exception:
            ms_src = ""
        if "ensure_mail_stage_attachments_schema(db)" not in ms_src:
            violations["contract_checks_failed"].append("g6_attachment_route_schema_selfheal_missing")

        # G1 API contract shape: list route must not expose legacy membership
        # params as first-class query inputs.
        list_route_match = re.search(
            r"@router\.get\(\"/items\".*?\)\s*def\s+list_items\((.*?)\)\s*->\s*EmailStageListResponse:",
            ms_src,
            re.DOTALL,
        )
        if list_route_match:
            sig = list_route_match.group(1)
            for forbidden_param in ("include_processed:", "ready_only:", "matching_status:"):
                if forbidden_param in sig:
                    violations["contract_checks_failed"].append(
                        f"g1_list_route_legacy_param_exposed:{forbidden_param.rstrip(':')}"
                    )
        else:
            violations["contract_checks_failed"].append("g1_list_route_signature_not_found")

        # Stage-1 visibility pagination contract: enforce explicit marker comment
        # and chunked visible-stream assembly in list_stage_items.
        if "apply documents_email exclusion before final pagination window" not in es_src:
            violations["contract_checks_failed"].append("g1_exclusion_before_pagination_marker_missing")

        # Outage hardening: run start default should be non-destructive.
        schema_path = root / "backend/app/schemas/email_stage.py"
        try:
            schema_src = schema_path.read_text(encoding="utf-8")
        except Exception:
            schema_src = ""
        if "reset_stage: bool = False" not in schema_src:
            violations["contract_checks_failed"].append("g1_reset_stage_default_not_false")

        # Frontend run-start call should not force reset_stage true.
        fe_path = root / "frontend/src/pages/EmailImportWizardPage.jsx"
        try:
            fe_src = fe_path.read_text(encoding="utf-8")
        except Exception:
            fe_src = ""
        if re.search(r"startRun\(\{[^}]*reset_stage:\s*true", fe_src):
            violations["contract_checks_failed"].append("g1_frontend_start_run_reset_true")

        if re.search(r"queryKey:\s*\[\s*['\"]email-stage-items['\"]", fe_src):
            violations["contract_checks_failed"].append("g1_frontend_staging_list_bootstrap_forbidden")

        if "mapLiveItemToStageRow" not in fe_src:
            violations["contract_checks_failed"].append("g1_frontend_run_live_list_mapper_missing")

        if "load_entity_master_prefill" not in es_src and "from app.services.matchers.invoice_bool import load_entity_master_prefill" not in es_src:
            violations["contract_checks_failed"].append("invoice_db_master_prefill_not_wired")

        # Doc-type module policy (mailstage-doctype-module-policy.mdc):
        # the matcher package must exist and route + module files must be present.
        matchers_root = root / "backend/app/services/matchers"
        for module_name in (
            "__init__.py",
            "types.py",
            "route.py",
            "email_bool.py",
            "invoice_bool.py",
            "subscheine_bool.py",
            "timesheet_bool.py",
            "generic_doc_bool.py",
        ):
            if not (matchers_root / module_name).is_file():
                violations["contract_checks_failed"].append(
                    f"doctype_module_missing:{module_name}"
                )
        if not (root / "backend/app/services/ocr_fallback.py").is_file():
            violations["contract_checks_failed"].append("ocr_fallback_module_missing")

        # Matcher wiring: production paths must call modular evaluators.
        if "evaluate_for_doctype(" not in es_src:
            violations["contract_checks_failed"].append("matcher_evaluate_for_doctype_not_wired")
        if "from app.services.matchers.email_bool import" not in es_src:
            violations["contract_checks_failed"].append("email_bool_not_imported")

        # Forbidden re-introduction of inline heuristics in email_stage orchestrator.
        forbidden_es_patterns = {
            "inline_classify_message": re.compile(r"^def _classify_message\(", re.M),
            "inline_extract_invoice_date": re.compile(r"^def extract_invoice_date_with_evidence\(", re.M),
            "ingest_already_archived_skip": re.compile(r"already_archived\s*=\s*_is_already_archived"),
            "commit_skipped_archived": re.compile(r"skipped_archived\s*=\s*_is_already_archived"),
            # Stage1 v2 plan: jeder Scan verarbeitet jede Mail. Skip-Pfad raus.
            "ingest_already_in_stage_skip": re.compile(r"mail_state\s*=\s*[\"']already_in_stage[\"']"),
            # Stage1 v2 plan: received_at ist String-Spalte; .isoformat() ohne
            # Typ-Check ist der bekannte Crash. `_iso_str()` ist die erlaubte
            # Helper-Variante (Typ-checked) und darf weiterhin existieren.
            "live_sync_received_at_isoformat_unsafe": re.compile(
                r"received_at\.isoformat\(\)"
            ),
        }
        for key, pattern in forbidden_es_patterns.items():
            if pattern.search(es_src):
                violations["contract_checks_failed"].append(key)

        # Stage1 v2 plan: update_stage_item must push DB truth into the live log
        # so Stage-1 selects stay stable across the next poll.
        update_fn_match = re.search(
            r"def update_stage_item\([^)]*\) -> MailStageItem:(.*?)(?:\n\s*\ndef\s|\Z)",
            es_src,
            re.DOTALL,
        )
        if update_fn_match:
            update_body = update_fn_match.group(1)
            if "_live_mail_sync_from_item" not in update_body:
                violations["contract_checks_failed"].append(
                    "update_stage_item_missing_live_sync"
                )
        else:
            violations["contract_checks_failed"].append("update_stage_item_not_found")

        # Stage1 v2 plan: frontend must keep local user edits winning over poll.
        if "userEditsById" not in fe_src or "USER_EDIT_FIELDS" not in fe_src:
            violations["contract_checks_failed"].append("frontend_user_edits_priority_missing")

        # Manual commit contract: no functional blockers in batch commit path.
        validate_fn_match = re.search(
            r"def _validate_confirmable\([^)]*\) -> None:(.*?)(?:\n\s*\ndef\s|\Z)",
            es_src,
            re.DOTALL,
        )
        if validate_fn_match:
            validate_body = validate_fn_match.group(1)
            forbidden_commit_raises = (
                "ocr_not_ready",
                "prematch_entity_missing",
                "classification_not_ready",
                "matching_score_below_threshold",
                "classification_required_fields_missing",
                "classification_validation_flags",
            )
            for code in forbidden_commit_raises:
                if code in validate_body:
                    violations["contract_checks_failed"].append(
                        f"commit_validate_functional_blocker:{code}"
                    )
        else:
            violations["contract_checks_failed"].append("commit_validate_confirmable_not_found")

        batch_commit_match = re.search(
            r"def batch_commit_stage_items\([^)]*\) -> dict\[str, Any\]:(.*?)(?:\n\s*\ndef\s|\Z)",
            es_src,
            re.DOTALL,
        )
        if batch_commit_match:
            batch_body = batch_commit_match.group(1)
            for forbidden_token in (
                "only_ready",
                "is_ready_for_stage_list",
                "matching_status",
                "ocr_ready",
                "finalize_contract_complete",
            ):
                if forbidden_token in batch_body:
                    violations["contract_checks_failed"].append(
                        f"commit_batch_functional_gate:{forbidden_token}"
                    )
        else:
            violations["contract_checks_failed"].append("commit_batch_stage_items_not_found")

        if "resolve_mandant_recipient_contact_prefill" not in es_src:
            violations["contract_checks_failed"].append(
                "mandant_recipient_contact_prefill_not_wired"
            )

        if "_is_mail_committed(" not in es_src:
            violations["contract_checks_failed"].append("stage_dedup_helper_missing")

        for forbidden_audit_token in (
            "mail_commit_audit",
            "MailCommitAudit",
            "_write_mail_commit_audit",
        ):
            if forbidden_audit_token in es_src:
                violations["contract_checks_failed"].append(
                    f"commit_audit_forbidden:{forbidden_audit_token}"
                )

        if "read_pdf_for_classification" not in es_src:
            violations["contract_checks_failed"].append("classification_read_pdf_not_wired")

        guard_path = root / "backend/scripts/check_classification_read_pdf_guard.py"
        if not guard_path.is_file():
            violations["contract_checks_failed"].append("classification_read_pdf_guard_missing")

        # R0 rules + docs (mailstage masterplan)
        for rel in (
            ".cursor/rules/mailstage-classification-system.mdc",
            ".cursor/rules/mailstage-commit-system.mdc",
            ".cursor/rules/mailstage-modularization-standard.mdc",
            ".cursor/rules/mailstage-db-driven-heuristics.mdc",
            "docs/classification_fallback_inventory.md",
            "docs/classification_system.md",
            "docs/commit_system.md",
            "docs/modularization_standard.md",
            "docs/db_driven_heuristics.md",
            "docs/email_importer_masterplan_traceability.md",
            "docs/heuristic_migration_inventory.md",
        ):
            if not (root / rel).is_file():
                violations["contract_checks_failed"].append(f"r0_doc_or_rule_missing:{rel}")

        stage1_smoke = root / "backend/scripts/stage1_complete_before_display_smoke.py"
        if not stage1_smoke.is_file():
            violations["contract_checks_failed"].append("stage1_complete_before_display_smoke_missing")

        form_parity_smoke = root / "backend/scripts/form_parity_smoke.py"
        if not form_parity_smoke.is_file():
            violations["contract_checks_failed"].append("form_parity_smoke_missing")

        heuristic_parity_smoke = root / "backend/scripts/heuristic_parity_smoke.py"
        if not heuristic_parity_smoke.is_file():
            violations["contract_checks_failed"].append("heuristic_parity_smoke_missing")

        audit_seeds = root / "backend/scripts/audit_heuristic_seeds.py"
        if not audit_seeds.is_file():
            violations["contract_checks_failed"].append("audit_heuristic_seeds_missing")

        # P-04 UX extend-only: EmailImportWizard must keep mapLiveItemToStageRow + table structure
        if "mapLiveItemToStageRow" not in fe_src:
            violations["contract_checks_failed"].append("p04_wizard_mapper_missing")
        if "MailMatchingFieldList" not in fe_src and "StageItemDetailPanel" in fe_src:
            detail_src = (root / "frontend/src/pages/email_import/StageItemDetailPanel.jsx").read_text(encoding="utf-8")
            if "MailMatchingFieldList" not in detail_src:
                violations["contract_checks_failed"].append("p04_matching_panel_missing")

        # Modularization: forms package when present must expose registry
        forms_registry = root / "backend/app/forms/registry.py"
        if forms_registry.is_file():
            fr_src = forms_registry.read_text(encoding="utf-8")
            if "get_form_module" not in fr_src:
                violations["contract_checks_failed"].append("forms_registry_missing_get_form_module")

        summary = {
            "generated_at": datetime.now(UTC).isoformat(),
            "scanned": len(rows),
            "violations": {k: len(v) for k, v in violations.items()},
            "samples": {k: v[:30] for k, v in violations.items()},
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        has_violation = any(len(v) > 0 for v in violations.values())
        if has_violation:
            sys.exit(2)
    finally:
        db.close()


if __name__ == "__main__":
    main()

