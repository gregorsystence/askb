# DB-Driven Heuristics

Human reference for `.cursor/rules/mailstage-db-driven-heuristics.mdc`.

## Tables

| Table | Purpose | Admin UI |
|-------|---------|----------|
| `document_types` | code, label, `storage_data_table` | existing |
| `document_value_buzzwords` | field_key, pattern, weight | `/einstellungen/heuristik` (S11) |
| `matching_rules` (new) | conditions/actions JSON | Heuristics page rules tab (S9) |
| `entity_emails` (new) | firm emails for matching | MandantsPage (S10) |
| `banking_accounts` (new) | IBAN/BIC | entity edit popups (S2–S3) |

## Execution order (frozen until BLOCK H parity)

1. DB buzzwords — `match_doc_type_from_buzzwords`
2. Hardcoded `term_catalog` — `_match_document_type_terms`
3. Hardcoded `_classify_message_fallback`
4. `validate_classification_candidate` + `arbitrate_doc_type_signals`
5. LLM — gated only (`LLM_CLASSIFY_CONFIDENCE_GATE=0.75`)
6. `rule_engine.apply_matching_rules` — **Shadow only** until HM-Checkpoint; **after** steps 1–4, **before** LLM

## Dependency graph (conceptual)

```mermaid
flowchart LR
  docTypes[document_types]
  buzz[document_value_buzzwords]
  rules[matching_rules]
  emailBool[email_bool]
  routeEval[evaluate_for_doctype]
  commitRoute[commit_for_doctype]
  docTypes --> routeEval
  docTypes --> commitRoute
  buzz --> emailBool
  rules --> emailBool
  emailBool --> routeEval
```

## Learn-from-correction examples

- `sender_email` → entity assignment (priority ≥ 300)
- `subject_contains` → mail doc_type
- `subject_matches ^(RE|AW):` → thread type

See `docs/heuristic_migration_inventory.md` for full hardcode → DB mapping.
