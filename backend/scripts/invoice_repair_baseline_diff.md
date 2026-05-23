# Invoice Repair Baseline Diff — a5d7bd7 vs Working Tree

Generated for Bereich 2a. Baseline: `a5d7bd7` ("BEFORE HEURISTK REFACTORING").

## Step 3 — Klassifizierung (Multi-Dokument)

| Change | Impact |
|--------|--------|
| `_attachment_classification_code`, `_recompute_item_classification_aggregate` | Per-attachment classification; mail aggregate from attachments |
| `_refresh_attachment_classification_from_signals` | RG PDF → tax_certificate override fix |
| `invoice_attachment` doc type added | Separate attachment-invoice path |

**Risk:** Attachment consensus can override mail-level type — intended for multi-doc.

## Step 4 — Preview / Bool merge (RC2, RC6, RC7)

| RC | Baseline a5d7bd7 | Working tree | Fix |
|----|------------------|--------------|-----|
| RC2 | Matcher merges invoice_nr, date, tax_id | Same 3 keys only | Merge all `INVOICE_AUTO_EXTRACTION_FIELDS` |
| RC6 | LLM when any prefill field empty | `tax_id: None` hardcoded in `_invoice_auto_fields_need_llm` | Read tax_id from features/typed |
| RC7 | `_prefer_mandant_recipient_fields` called | Removed from preview merge path | Restore call after auto+LLM merge |
| — | Full INVOICE_PREFILL_FIELDS auto→LLM | Split auto vs party db_master only | Keep party DB-first; restore auto field chain |

## Step 5 — Takeover / Commit suggestion (RC3, RC5)

| RC | Issue | Fix |
|----|-------|-----|
| RC3 | Duplicate `value_gross_euro` key in dict literal | Single gross assignment |
| RC5 | `_build_takeover_suggestion` only contractor master | Also `load_entity_master_prefill` for lieferant |

## Step 6 + Commit (RC1, RC4)

| RC | Issue | Fix |
|----|-------|-----|
| RC1 | `default_payload` missing `tax_id` | Add from suggestion/preview |
| RC4 | Hard-null recipient when mandant resolve fails | Use preview `mandant_match` + prefill before null |
| — | Commit monolithic in `_sync_*` | `commit_invoice.py` + `commit_for_doctype` router |

## New modules (post-baseline)

- `heuristic_engine.py` — prefill orchestration (invoice path must delegate to `build_attachment_invoice_preview`)
- Uncommitted preview refactor with `evaluate_policy` late merge

## Golden-PDF regression patterns (22.05.)

- 38× missing `tax_id` → RC1 + RC2
- 4× missing mandant/recipient → RC4 + RC7
- 3× missing amounts → RC3 + preview→commit parity
