# Email Importer Audit — 2026-05-23

Honest status after plan todo review. **Plan frontmatter was marked complete prematurely**; this doc reflects code/runtime truth.

## Stage-1 Liste leer — Root Causes (fixed this session)

| Bug | Effect | Fix |
|-----|--------|-----|
| `persist` check set to `running` mid-pipeline (Step 4) | If ingest aborted, `persist` stuck → UI gate blocks row | Removed mid-pipeline `persist` update; only final Step 8 |
| `ocr_enrichment` left `running` when OCR not 100% ready | Mails with partial OCR never appear in Stage-1 | Mark `done` after enrichment pass; detail shows partial failures |
| New `MailStageItem` used `stage_item_mail_body_text(item)` before `item` exists | Potential `NameError` on first insert | Use `msg.body_preview` |
| Frontend gate ignored `failed` check status | Exception path left rows invisible | Accept `failed` as terminal for display gate |

**Architecture (unchanged, correct):** One mail = one cluster. `mail_stage_items` + `mail_stage_attachments` processed in `_ingest_single_mail_into_stage`; Stage-1 table fed only from live-log when **all** checks complete (`mapLiveItemToStageRow`).

**Not a separate document queue:** `mail_to_classify` is inbox discovery/work queue → feeds same ingest pipeline. Documents are not classified in a parallel queue; attachment OCR/classify runs inside the mail ingest cluster (Steps 4–6).

## Dual paths / multiple SoT (problems)

| Area | Legacy / duplicate | Authoritative SoT | Status |
|------|-------------------|-------------------|--------|
| Banking | `mandant_banken` model + `MandantBank` in `bank_statement_bool` | `banking_accounts` | **Fixed** bank_statement_bool → BankingAccount; table dropped (0091) |
| Customer docs | `documents_customer` model file | `documents_projects` table | Model file legacy; table renamed 0088 |
| Commit | `batch_commit_stage_items` vs `execute_commit_batch` | Both call `_commit_stage_item_strict` | Orchestrator restored auto-merge parity |
| Classification | Legacy code + DB mirror (`matching_rules`, buzzwords) | Legacy authoritative until HM checkpoint | Shadow-only by design |
| Stage-1 list | Live-log in-memory vs `mail_stage_items` DB | Live-log during run; DB on reconnect | Reconnect only when live-log empty |

## DB tables — deprecated vs not implemented

### Deprecated (do not use for new code)

| Table | Replacement | Notes |
|-------|-------------|-------|
| `mandant_banken` | `banking_accounts` | Dropped 0091; proxy API `/mandant-banks` only |
| `documents_customer` | `documents_projects` | Renamed 0088 |

### Active — mail stage cluster

| Table | Role |
|-------|------|
| `mail_stage_runs` | Scan session |
| `mail_stage_items` | One row per mail in stage |
| `mail_stage_attachments` | Attachments belong to mail item (same cluster) |
| `mail_to_classify` | Pre-stage inbox queue → ingest (not Stage-1 list SoT) |

### Active — heuristics (BLOCK H)

| Table | Role |
|-------|------|
| `document_value_buzzwords` | DB mirror + admin |
| `matching_rules` | Shadow rules until checkpoint |
| `entity_emails` | Domain matching |
| `banking_accounts` | Banking + Step 7 |

### Exists but limited / legacy

| Table | Status |
|-------|--------|
| `documents` | Hybrid/generic; invoices use `documents_invoices` |
| `mail_storage` | Stage-linked storage during commit path |
| `entity_email_match_patterns` | Legacy patterns; `entity_emails` preferred |

## Plan todos — honest reassessment

Many plan items were **marked completed without runtime proof**. Minimum re-verify before trusting:

- Stage-1 scan → rows appear mail-by-mail
- Commit batch after enrichment approval
- Heuristic admin CRUD on production data volume

**Do not delete legacy heuristics** until explicit HM user checkpoint (BLOCK H).
