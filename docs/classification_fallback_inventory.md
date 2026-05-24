# Classification Fallback & Blocker Inventory

Bindendes Ist-Inventar. **SHALL NOT** erweitern ohne User-Freigabe.  
Cursor rules: `.cursor/rules/mailstage-classification-system.mdc`, `mailstage-commit-system.mdc`.

## V.8.1 Fallback-Pfade

| ID | Pfad | Datei | Zeilen | Funktion | Ist-Verhalten | Regel |
|----|------|-------|--------|----------|---------------|-------|
| FB-01 | Mail keyword chain | `backend/app/services/matchers/email_bool.py` | 1767–1874 | `_classify_message_fallback` | Hardcoded keywords → `validate_classification_candidate` | **SHALL NOT erweitern** — neue Regeln → `matching_rules` |
| FB-02 | Mail LLM gate low | `backend/app/services/matchers/email_bool.py` | 2393–2422 | `resolve_message_classification` | heuristic `other` → LLM conf ≥ **0.35** → sonst `other_proof` | Gate **SHALL NOT** senken ohne Freigabe |
| FB-03 | Mail no-attachment | `backend/app/services/matchers/email_bool.py` | 2334–2362 | `resolve_message_classification` | `resolve_no_attachment_classification` / invoice subject | Verhalten frozen |
| FB-04 | Attachment no text | `backend/app/services/matchers/classify_attachment.py` | 63–70 | `classify_attachment_after_text` | `mail_heuristic_no_text` ohne `evaluate_for_doctype` | **SHALL NOT** zu silent `other` ändern |
| FB-05 | Attachment validate miss | `backend/app/services/matchers/classify_attachment.py` | 79–80, 112 | `classify_attachment_after_text` | `initial_code = mail_heuristic` | Fallback-Kette dokumentiert |
| FB-06 | Attachment subscheine route | `backend/app/services/matchers/classify_attachment.py` | 92 | `classify_attachment_after_text` | `route_code = "other_proof"` | **SHALL NOT** neues Routing hier |
| FB-07 | Attachment invoice_anhang lock | `backend/app/services/matchers/classify_attachment.py` | 43–52 | `classify_attachment_after_text` | Early return `invoice_attachment` | Frozen shortcut |
| FB-08 | LLM classify gate | `backend/app/services/matchers/heuristic_engine.py` | 18, 114–118, 207 | `_needs_llm_classify` | `other`/`other_proof` oder conf < **0.75** | Gate **SHALL NOT** senken |
| FB-09 | Route generic | `backend/app/services/matchers/route.py` | 124–126 | `evaluate_for_doctype` | Unmatched → `generic_doc_bool.evaluate` | **SHALL NOT** für neue doc-types |
| FB-10 | Buzzword regex skip | `backend/app/services/matchers/doc_type_buzzwords.py` | 30–37 | `match_doc_type_from_buzzwords` | `except re.error: continue` | Admin-UI Fix; **SHALL NOT** stilles skip erweitern |
| FB-11 | Buzzword db empty | `backend/app/services/matchers/doc_type_buzzwords.py` | — | `match_doc_type_from_buzzwords` | `(None, [])` wenn keine Rows | DB-driven Pflicht |
| FB-12 | Preview rebuild swallow | `backend/app/services/email_stage.py` | 323–366 | `_apply_attachment_classification` | `except Exception: pass` | **SHALL NOT** replizieren |
| FB-13 | Invoice LLM second pass | `backend/app/services/email_stage.py` | 1898 | `build_attachment_invoice_preview` | `allow_llm_fallback` + `_invoice_auto_fields_need_llm` | Gate frozen |
| FB-14 | Contact text fallback | `backend/app/services/email_stage.py` | 631–654, 1674–1683 | `_extract_contact_fields_from_text` | Party fields aus Text wenn DB leer | **SHALL NOT** als Commit-Quelle |
| FB-15 | Analysis fingerprint skip | `backend/app/services/email_stage.py` | 7300–7311 | `_analyze_attachment` | Skip re-analyze wenn fingerprint+done | Performance OK; **SHALL NOT** Classify-Bypass bei `needs_classification` |
| FB-16 | OCR enrichment cache | `backend/app/services/email_stage.py` | 5680–5685 | `_ingest_single_mail_into_stage` | `cache_skip` wenn enrichment complete | BLOCK 0 — kein Listen-Shortcut |
| FB-17 | Vision OCR | `backend/app/services/email_stage.py` | 6924–6926 | `_attachment_contract` | Vision nur `not has_text` | Invariante OCR text-first |
| FB-18 | Vision flag | `backend/app/services/email_stage.py` | 3413–3414 | ingest OCR path | `vision_fallback_used` flag | Kein Vision bei Text |
| FB-19 | List enrichment except | `backend/app/services/email_stage.py` | 6391–6408 | list enrichment loop | `except Exception` → cached counts | **SHALL NOT** erweitern |
| FB-20 | Reclassify batch except | `backend/app/tools/reclassify/orchestrator.py` | batch loop | `run_reclassification_batch` | per-item failed++ | Fehler in Response; **SHALL NOT** silent |

## V.8.2 Blocker-Pfade

| ID | Pfad | Datei | Zeilen | Funktion | Ist-Verhalten | Regel |
|----|------|-------|--------|----------|---------------|-------|
| BL-01 | Commit gate | `backend/app/services/matchers/commit_invoice.py` | 26–58 | `_commit_gate` | `finalize_contract_complete` + keine `blocking_reasons` | Änderung nur mit Freigabe |
| BL-02 | Commit ineligible API | `backend/app/services/matchers/commit_invoice.py` | 95–114 | `commit_invoice_document` | `commit_eligible: False` + edge_report | **SHALL NOT** neuer Gate ohne UX |
| BL-03 | Preview commit_eligible | `backend/app/services/email_stage.py` | 2168, 2215 | `build_attachment_invoice_preview` | `_commit_gate` in preview payload | UI muss Gründe zeigen |
| BL-04 | Unsupported commit skip | `backend/app/services/matchers/commit_route.py` | 58 | `commit_for_doctype` | `skipped=True`, status `unsupported` | Sichtbarer Fehler — **SHALL NOT** silent |
| BL-05 | needs_review matching | `backend/app/services/matchers/email_bool.py` | 1443, 1491, 1644, 1665, 2852–2874 | `recompute_item_matching` / identity | `matching_status=needs_review` | **SHALL NOT** ohne Handlungshinweis |
| BL-06 | needs_review ingest | `backend/app/services/email_stage.py` | 5372, 5562 | `_ingest_single_mail_into_stage` | initial / conflict → needs_review | Frozen |
| BL-07 | Stage ready filter | `backend/app/services/email_stage.py` | 6415–6421 | list enrichment | `is_ready_for_stage_list` composite | Präsentation — nicht Listen-Gate |
| BL-08 | Entity unknown | `backend/app/services/email_stage.py` | 3956 | prematch helper | returns `needs_review` | Frozen |

**Entfernung/Umstellung:** einzeln mit User-Freigabe + Smoke + Checkpoint P/V.
