# Email Importer Masterplan — Traceability Matrix

Bindendes Mapping Planpunkt → Datei → Tabelle → Funktion.

## BLOCK 0 — Stage-1 Liste (absolut unantastbar ohne User-Freigabe)

| Regel | Ist-Implementierung | Verifikation |
|-------|---------------------|--------------|
| Live-log only während Scan | `GET /mail-stage/runs/{run_id}/live-log` | `EmailImportWizardPage.jsx` polling |
| Reload → leere Tabelle | Kein `listItems` ohne `run_id` on mount | `check_mailstage_best_practice_guards.py` G1 |
| Zeile erst nach allen Checks | `mapLiveItemToStageRow` → `null` bis complete | `stage1_complete_before_display_smoke.py` |
| `LIVE_CHECK_ORDER` Backend | `email_stage.py` `LIVE_CHECK_ORDER` | Frontend `isLiveMailProcessingComplete` sync |
| Kein `localStorage.runId` | Session-only `runId` state | Guard G2 |
| Attachment bootstrap verboten | Keine Stage-1-Zeile durch separates Attachment-Laden | Smoke + G1 |

**Frozen check order (Backend):** `stage_lookup` → `attachment_fetch` → `ocr` → `ocr_enrichment` → `mail_entity_match` → `mail_classification` → `doc_classification` → `doc_entity_match` → `master_data_prep` → `persist`

## BLOCK P — Implementierungs-Grundsätze (bindend)

| # | Grundsatz | SHALL | Verifikation |
|---|-----------|-------|--------------|
| P.1 | UX nur ergänzen | Panels/Ampeln/Modals additiv | `check_mailstage_best_practice_guards.py` P-04 |
| P.2 | 1:1 beibehalten | Bestehende Tabelle/Expand unverändert | Guard + Code-Review |
| P.3 | UX abstimmen | Sichtbare UX-Änderung nur mit User-Freigabe | Plan + Chat |
| P.4 | Stop bei Bruch | Contract-Bruch → STOP | Guards exit ≠ 0 |
| P.5 | Keine Parallel-Pfade | Unklarheit → User fragen | AGENTS.md scope |
| P.6 | Keine neuen Fallbacks | Fehler sichtbar | `classification_fallback_inventory.md` |
| P.7 | Keine neuen Blocker | Fehlende Daten anzeigen + Nachpflege | Commit gates dokumentiert |
| P.8 | Performance + Korrektheit | Batch deterministisch | LIVE_CHECK_ORDER |
| P.9 | Ziel Vollautomatik | Langfrist auto-commit nach Regelbasis | matching_rules + HM |

Rule: `.cursor/rules/mailstage-classification-engine-frozen.mdc` + `.cursor/rules/mailstage-modularization-standard.mdc`

## BLOCK V — Verweis Inventar

Vollständige FB/BL-Matrix: `docs/classification_fallback_inventory.md`  
Architektur-Index: `docs/email_importer_classification_inventory.md`

---

| Plan-ID | Anforderung | Backend | Funktionen | DB | Frontend | API |
|---------|-------------|---------|------------|-----|----------|-----|
| 0.1 | Mail-by-mail complete before display | `email_stage.py` | `_ingest_single_mail_into_stage`, `build_run_live_log` | `mail_stage_items` | `EmailImportWizardPage.jsx` `isLiveMailProcessingComplete` | `GET /mail-stage/runs/{id}/live-log` |
| 0.2 | No attachment bootstrap list | `email_stage.py` | `_ingest_stage_item_attachments` | — | `mapLiveItemToStageRow` | — |
| 6.x | Form modularization | `backend/app/forms/*` | `get_form_module`, `build_submit_plan` | — | `frontend/src/forms/*` | `/api/v1/forms/*` |
| 1.0 | banking_accounts | `models/banking_account.py` | CRUD routes | `banking_accounts` | entity pages popup | `/api/v1/banking-accounts` |
| 2.2 | Mail matching UX | `email_bool.py`, `email_stage.py` | `build_mail_matching_preview` | — | `MailMatchingFieldList.jsx` | classification-bundle |
| 2.3 | Doc matching per attachment | `email_stage.py` | `build_attachment_matching_preview` | — | scope=attachment panel | — |
| 2.4 | documents_projects | `document_project.py` | `_sync_*_from_stage_item` | `documents_projects` | mailboxAttachmentApi | typed_storage |
| 2.5 | email doc types | `seed.py` | — | `document_types` | mail classify select | — |
| 3.3 | matching_rules | `rule_engine.py` | `apply_matching_rules` | `matching_rules` | SettingsHeuristicsPage | `/api/v1/matching-rules` |
| 3.5/7 | Step 7 batch | `master_data_batch.py`, `orchestrator.py` | `run_step7_for_stage_item`, `execute_commit_bundle` | `banking_accounts`, `*_contacts` | Stammdaten prüfen badge | forms submit |
| 4 | entity_emails | `models/entity_email.py` | `score_entity_records` | `entity_emails` | MandantsPage | CRUD API |
| 5 | Remove Öffnen link | — | — | — | `DocumentsOverviewPage.jsx` | — |
| 7 | Heuristik admin | `buzzwords.py` | CRUD | `document_value_buzzwords` | `SettingsHeuristicsPage.jsx` | `/api/v1/buzzwords` |
| 8 | Fallback inventory | — | FB/BL refs | — | — | — |

See also: `docs/classification_fallback_inventory.md`, `docs/classification_system.md`, `docs/commit_system.md`.
