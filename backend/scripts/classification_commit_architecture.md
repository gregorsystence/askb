# Classification & Commit Architecture Audit

Stand: Implementierung Phase A–C (Start) gemäß Architektur-Audit-Plan.

## Klassifizierung — Ist-Pfade

| Pfad | Entry | Matcher | Text-Gate | Buzzwords DB |
|------|-------|---------|-----------|--------------|
| **Mail Stage** | `_extract_attachment_features` | `classify_attachment_after_text` → `evaluate_for_doctype` | Ja (OCR/Text zuerst) | `document_value_buzzwords` (`doc_type_*`) |
| **SharePoint Import** | `document_import._process_single_file` | `evaluate_for_doctype` / `subscheine_bool` | Ja (`read_pdf_for_classification`) | Indirekt via Matcher |
| **Reclassify** | `classify_document_for_reclassification` | `classify_attachment_after_text` + `evaluate_for_doctype` | Ja | Ja (wenn DB-Session) |

### Mail vs SharePoint (vorher / nachher)

**Vorher:** Mail nutzte primär hardcoded `email_bool._match_document_type_terms`; SharePoint lief `extract_metadata()` vor `subscheine_bool`.

**Nachher (Phase B):**

- Mail: Nach Textread ruft `classify_attachment_after_text` den Router `evaluate_for_doctype` auf.
- SharePoint: Primär `evaluate_for_doctype`; `extract_metadata` nur Fallback wenn kein `cert_type`.
- Gegenvalidierung: `classification_validate.validate_classification_candidate` (z. B. Steuerschuld ≠ A1).

## Commit — Ist-Pfade

| Pfad | Entry | Persistenz |
|------|-------|------------|
| **Mail Stage** | `batch_commit_stage_items` → `_commit_stage_item_strict` | SU-Scheine via `commit_for_doctype` (Phase C); Rest weiter `_sync_*` |
| **SharePoint** | `commit_candidates` | Inline `Document`-Insert (noch nicht vollständig migriert) |
| **Reclassify** | `persist_reclassification` | Subscheine committed → `commit_for_doctype` |
| **API** | `POST /documents/commit` | `commit_for_doctype` |

## Symmetrie-Ziel

```mermaid
flowchart LR
  eval["evaluate_for_doctype"]
  commit["commit_for_doctype"]
  mail["Mail Batch"]
  sp["SharePoint"]
  api["POST /documents/commit"]
  eval --> commit
  mail --> commit
  sp --> commit
  api --> commit
```

**Noch offen (Phase C Fortsetzung):** Invoice/Order/Bank `_sync_*` aus `email_stage.py` extrahieren; SharePoint `commit_candidates` auf Router umstellen.

## Hebebühnenschein — Kein Ablaufdatum

| Layer | Regel |
|-------|--------|
| DB | `document_types.has_expiry = false` für `lift_platform_license` |
| `subscheine_bool` | `CERT_TYPES_NO_EXPIRY = {lift_certificate}` |
| Mail LLM | Prompt `lift_platform_license` ohne `valid_until` |
| Commit | `commit_subscheine_document` setzt `valid_until = NULL` |
| Reclassify | `field_schema_for_doc_type` ohne `valid_until` |

## Module

- [`route.py`](../app/services/matchers/route.py) — Klassifizierung
- [`commit_route.py`](../app/services/matchers/commit_route.py) — Commit-Router
- [`classify_attachment.py`](../app/services/matchers/classify_attachment.py) — Mail/Reclassify Phase B
- [`doc_type_buzzwords.py`](../app/services/matchers/doc_type_buzzwords.py) — DB-Buzzwords
- [`classification_validate.py`](../app/services/matchers/classification_validate.py) — Gegenvalidierung
