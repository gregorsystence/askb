# Heuristic Migration Inventory (BLOCK H)

Human reference for hardcoded classification heuristics → DB mirrors.  
Legacy code in `email_bool.py` **SHALL NOT** be removed until `heuristic_parity_smoke.py` is green (HM-06 checkpoint).

**Source scripts:** `migrate_term_catalog_to_buzzwords.py`, `migrate_message_fallback_to_matching_rules.py`, `migrate_arbitrator_to_buzzwords.py`, `migrate_bool_module_keywords.py`, `heuristic_parity_smoke.py`.

**Priority bands:** buzzwords `100`; matching_rules legacy mirror `100–199`; learn-from-correction `≥300`.

---

## HM-TC — term_catalog (`_match_document_type_terms`)

| ID | doc_type_code | Legacy location | Lines | Terms (count) | DB target | Migration script |
|----|---------------|-----------------|-------|---------------|-----------|------------------|
| HM-TC-01 | `a1` | `email_bool._match_document_type_terms` | 1728 | 8 | `document_value_buzzwords.doc_type_a1` | `migrate_term_catalog_to_buzzwords.py` |
| HM-TC-02 | `first_aid_certificate` | same | 1729 | 4 | `doc_type_first_aid_certificate` | same |
| HM-TC-03 | `trade_registration` | same | 1730 | 3 | `doc_type_trade_registration` | same |
| HM-TC-04 | `tax_certificate` | same | 1731–1745 | 10 | `doc_type_tax_certificate` | same |
| HM-TC-05 | `insurance` | same | 1747 | 6 | `doc_type_insurance` | same |
| HM-TC-06 | `forklift_license` | same | 1748 | 4 | `doc_type_forklift_license` | same |
| HM-TC-07 | `lift_platform_license` | same | 1749 | 8 | `doc_type_lift_platform_license` | same |
| HM-TC-08 | `welder_pass` | same | 1750 | 6 | `doc_type_welder_pass` | same |
| HM-TC-09 | `contract` | same | 1751 | 5 | `doc_type_contract` | same |
| HM-TC-10 | `customer_timesheet` | same | 1752 | 3 | `doc_type_customer_timesheet` | same |
| HM-TC-11 | `subcontractor_timesheet` | same | 1753 | 3 | `doc_type_subcontractor_timesheet` | same |
| HM-TC-12 | `subcontractor_invoice` | same | 1754 | 9 | `doc_type_subcontractor_invoice` | same |
| HM-TC-13 | `purchase_order` | same | 1755 | 5 | `doc_type_purchase_order` | same |
| HM-TC-14 | `bank_statement` | same | 1756 | 4 | `doc_type_bank_statement` | same |
| HM-TC-15 | `order_attachment` | same | 1757 | 3 | `doc_type_order_attachment` | same |
| HM-TC-16 | `contract_attachment` | same | 1758 | 3 | `doc_type_contract_attachment` | same |
| HM-TC-17 | `construction_plan` | same | 1759 | 3 | `doc_type_construction_plan` | same |

Canonical mirror: `backend/scripts/migrate_term_catalog_to_buzzwords.py` → `TERM_CATALOG` (17 codes).

---

## HM-FB — `_classify_message_fallback` branches

| ID | Branch | Legacy location | Lines | Output doc_type | DB target | Priority |
|----|--------|-----------------|-------|-----------------|-----------|----------|
| HM-FB-01 | A1 keywords + `\ba1\b` regex | `email_bool._classify_message_fallback` | 1809–1824 | `a1` (validated) | `matching_rules` `mail_doc_type_fallback` | 100 |
| HM-FB-02 | Ersthelfer / first aid | same | 1825–1826 | `first_aid_certificate` | same | 101 |
| HM-FB-03 | Gewerbeanmeldung / trade registration | same | 1827–1828 | `trade_registration` | same | 102 |
| HM-FB-04a | Invoice + subunternehmer/su | same | 1829–1831 | `subcontractor_invoice` | same | 103 |
| HM-FB-04b | Invoice + Polish sender/signals | same | 1832–1833 | `subcontractor_invoice` | same | 104 |
| HM-FB-04c | Invoice default | same | 1834 | `supplier_invoice` | same | 105 |
| HM-FB-05 | Steuer / §13b / Finanzamt | same | 1835–1853 | `tax_certificate` | same | 106 |
| HM-FB-06 | Versicherung / polisa | same | 1854–1855 | `insurance` | same | 107 |
| HM-FB-07 | Staplerschein / forklift | same | 1856–1857 | `forklift_license` | same | 108 |
| HM-FB-08 | Hebebühne / lift platform | same | 1858–1859 | `lift_platform_license` | same | 109 |
| HM-FB-09 | Schweisserpass / welder | same | 1860–1861 | `welder_pass` | same | 110 |
| HM-FB-10 | Vertrag / contract | same | 1862–1863 | `contract` | same | 111 |
| HM-FB-11a | Timesheet + kunde/customer | same | 1864–1866 | `customer_timesheet` | same | 112 |
| HM-FB-11b | Timesheet default | same | 1867 | `subcontractor_timesheet` | same | 113 |
| HM-FB-12 | Kontoauszug / bank statement | same | 1868–1869 | `bank_statement` | same | 114 |
| HM-FB-13 | Bestellung / purchase order | same | 1870–1871 | `purchase_order` | same | 115 |
| HM-FB-14 | `infer_classification_from_text` | same | 1872–1874 | inferred or `other` | `classification_validate._POSITIVE_SIGNALS` | 116 |

Migration script: `backend/scripts/migrate_message_fallback_to_matching_rules.py` (`FALLBACK_RULES`, priority 100–116).

---

## HM-AR — `classification_arbitrator` labels & regex

| ID | Signal group | Legacy location | Lines | DB target field_key | Migration script |
|----|--------------|-----------------|-------|---------------------|------------------|
| HM-AR-01 | `_STATEMENT_LABELS` | `classification_arbitrator.py` | 12–20 | `arbitrator_statement_label` | `migrate_arbitrator_to_buzzwords.py` |
| HM-AR-02 | `_ORDER_LABELS` | same | 21–28 | `arbitrator_order_label` | same |
| HM-AR-03 | `_INVOICE_LABELS` | same | 29–35 | `arbitrator_invoice_label` | same |
| HM-AR-04 | `_TRANSACTION_KEYWORDS` | same | 53 | `arbitrator_transaction_keyword` | same |
| HM-AR-05 | `_BANK_KEYWORDS` | same | 54 | `arbitrator_bank_keyword` | same |
| HM-AR-06 | `_POSITION_KEYWORDS` | same | 55 | `arbitrator_position_keyword` | same |
| HM-AR-07 | `_ORDER_NR_PATTERN` | same | 36–39 | `arbitrator_order_nr_regex` (is_regex) | same |
| HM-AR-08 | `_FV_INVOICE_PATTERN` | same | 40–43 | `arbitrator_fv_invoice_regex` | same |
| HM-AR-09 | `_FS_INVOICE_PATTERN` | same | 11 | `arbitrator_fs_invoice_regex` | same |
| HM-AR-10 | `_INVOICE_NR_PATTERN` | same | 44–47 | `arbitrator_invoice_nr_regex` | same |
| HM-AR-11 | `_IBAN_PATTERN` | same | 6–9 | `arbitrator_iban_regex` | same |
| HM-AR-12 | Invoice attachment name/text patterns | same | 58–63 | `arbitrator_invoice_attachment_regex` | same |

Runtime entry: `arbitrate_doc_type_signals` (lines 153–221).

---

## HM-VAL — `validate_classification_candidate` positive signals

| ID | doc_type_code | Legacy location | Lines | Signal count | DB target |
|----|---------------|-----------------|-------|--------------|-----------|
| HM-VAL-01 | `a1` | `classification_validate._POSITIVE_SIGNALS` | 12–23 | 9 | `validate_signal_a1` |
| HM-VAL-02 | `tax_certificate` | same | 24–41 | 16 | `validate_signal_tax_certificate` |
| HM-VAL-03 | `welder_pass` | same | 42–51 | 8 | `validate_signal_welder_pass` |
| HM-VAL-04 | `lift_platform_license` | same | 52–64 | 11 | `validate_signal_lift_platform_license` |
| HM-VAL-05 | `forklift_license` | same | 65–72 | 7 | `validate_signal_forklift_license` |
| HM-VAL-06 | `first_aid_certificate` | same | 73–78 | 4 | `validate_signal_first_aid_certificate` |
| HM-VAL-07 | `insurance` | same | 79–85 | 5 | `validate_signal_insurance` |
| HM-VAL-08 | `trade_registration` | same | 86–93 | 5 | `validate_signal_trade_registration` |
| HM-VAL-09 | `contract` | same | 94–101 | 6 | `validate_signal_contract` |
| HM-VAL-10 | `_A1_COUNTER_OVERRIDE` | same | 105–156 | 4 override groups | `validate_a1_counter_override` (documented only) |

Counter-validation runtime: `validate_classification_candidate` (lines 249–324).

---

## HM-BOOL — doc-type bool module keywords

| ID | Module | Legacy location | Keyword groups | DB target | Migration script |
|----|--------|-----------------|----------------|-----------|------------------|
| HM-BOOL-01 | `invoice_bool.py` | lines 58–120, 487+ | invoice_no, correction, date labels, PL signals | `invoice_*` buzzwords | `migrate_bool_module_keywords.py` |
| HM-BOOL-02 | `subscheine_bool.py` | lines 50–93 | cert type labels, date/ref labels | `schein_*` buzzwords | same |
| HM-BOOL-03 | `timesheet_bool.py` | lines 13–48 | type/period/hours labels, header aliases | `timesheet_*` buzzwords | same |

Inventory-only by default; `--apply` inserts missing rows with `source=legacy_bool_mirror`.

---

## Execution checklist (HM-06)

1. Run migrations dry-run: term_catalog, fallback rules, arbitrator, bool keywords.
2. `--apply` each migration in order (100-band buzzwords, then 100–199 rules).
3. `heuristic_parity_smoke.py` — legacy `classify_mail_heuristic` vs DB mirror stub, golden case per HM-TC code.
4. `migrate_term_catalog_to_buzzwords.py --verify-no-drift` — TERM_CATALOG matches live `email_bool.py` catalog.
5. User checkpoint before removing shadow-only legacy paths.
