# Email Importer Classification Inventory (BLOCK V)

Bindendes Architektur-Inventar aus Masterplan BLOCK V.  
Vollständige FB/BL-Zeilenreferenzen: `docs/classification_fallback_inventory.md`.

## V.1 Architektur-Flow (Ist — geschützt)

Ingest → `resolve_message_classification` → identity → attachment text gate → `classify_attachment_after_text` → buzzwords → validate → `evaluate_for_doctype` → bool modules → commit via `commit_for_doctype`.

## V.2 Entry Points (SHALL NOT umgehen)

| Ebene | Funktion | Datei |
|-------|----------|-------|
| Mail classify | `resolve_message_classification` | `backend/app/services/matchers/email_bool.py` |
| Mail identity | `apply_identity_first_resolution` | `email_bool.py` |
| Attachment classify | `classify_attachment_after_text` | `backend/app/services/matchers/classify_attachment.py` |
| Attachment pipeline | `HeuristicEngine.run_attachment_classification` | `backend/app/services/matchers/heuristic_engine.py` |
| Field extraction | `evaluate_for_doctype` | `backend/app/services/matchers/route.py` |
| Commit | `commit_for_doctype` | `backend/app/services/matchers/commit_route.py` |
| Reclassify | `run_reclassification` | `backend/app/tools/reclassify/orchestrator.py` |

## V.3 Matcher-Module

| Modul | Doc-Typ-Familie |
|-------|-----------------|
| `email_bool.py` | Mail + arbitration |
| `invoice_bool.py` | Rechnungen |
| `subscheine_bool.py` | Scheine/Zertifikate |
| `timesheet_bool.py` | Stundenzettel |
| `order_bool.py`, `contract_bool.py`, `bank_statement_bool.py` | Bestellung/Vertrag/Kontoauszug |
| `generic_doc_bool.py` | Fallback (bestehend — SHALL NOT für neue Typen) |
| `classification_arbitrator.py` | Signal-Arbitration |

## V.8 Verbotsliste

| Kategorie | Doc | Regel |
|-----------|-----|-------|
| Fallbacks FB-01…FB-20 | `classification_fallback_inventory.md` | SHALL NOT erweitern ohne Freigabe |
| Blocker BL-01…BL-08 | `classification_fallback_inventory.md` | SHALL NOT neuer Gate ohne UX |

Human references: `docs/classification_system.md`, `docs/commit_system.md`, `docs/heuristic_migration_inventory.md` (BLOCK H).
