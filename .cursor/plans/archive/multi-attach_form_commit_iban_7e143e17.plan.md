---
name: Multi-Attach Form Commit IBAN
status: deprecated
deprecated: true
deprecated_at: "2026-05-25"
deprecated_reason: "Monolithischer Sammelplan überlappt mit abgeschlossenen/teilweise umgesetzten Einzelplänen; keine aktive Umsetzung mehr."
supersedes:
  - path: .cursor/plans/archive/mailstage-multi-attachment-stability_3e3f9efa.plan.md
    scope: "Phase 1 — Multi-Attach UI/Viewer/Quality-Gate (abgeschlossen)"
  - path: /root/.cursor/plans/vertraege-integration_3482d075.plan.md
    scope: "Phase 2 — Vertrag-Prefill/Commit (weitgehend im Code)"
  - note: "Phase 3 (documents_other Commit) und Phase 4 (Step-7 IBAN-Prefill) bei Bedarf als neue, fokussierte Einzelpläne anlegen — nicht über diesen Plan."
overview: "DEPRECATED — Diagnose zu Multi-Attach-Form-Routing, sonstige Commit, IBAN Step 7. Nicht mehr aktiv verfolgen."
todos:
  - id: p1-multi-attach-routing
    content: "Phase 1: isFullInvoiceContext + Backend invoice_like/_attachment_classification_code attachment-scoped; Smoke 3-Anhang-Fall"
    status: cancelled
  - id: p2-contract-prefill
    content: "Phase 2: contract_bool Preview + Feld-Mapping contract_number/issue_date für contractFormModule"
    status: cancelled
  - id: p3-other-commit
    content: "Phase 3: documents_other Seed + _sync_non_invoice via commit_document_other + storage_concept_status; Smoke other commit"
    status: cancelled
  - id: p4-iban-step7
    content: "Phase 4: extract_bank_hints_from_text in master_data_batch + Step7AddAccountForm preferred_iban; Smoke IBAN prefill"
    status: cancelled
isProject: false
---

# DEPRECATED — Multi-Attach Formulare, sonstige Commit, IBAN

> **Dieser Plan ist deprecated (2026-05-25).** Er wird nicht mehr aktiv umgesetzt, um Überschneidungen mit anderen Plänen zu vermeiden.
>
> **Stattdessen:**
> - Multi-Attach-Stabilität → [`mailstage-multi-attachment-stability_3e3f9efa.plan.md`](mailstage-multi-attachment-stability_3e3f9efa.plan.md) (archiviert, todos completed)
> - Verträge → [`vertraege-integration_3482d075.plan.md`](/root/.cursor/plans/vertraege-integration_3482d075.plan.md)
> - Offene Restlücken (Form-Routing A1–A4, `other`-Commit B1/B4, Step-7-IBAN) → **neue Einzelpläne** bei expliziter User-Freigabe
>
> Integrations-Audit (Stand Code): [`multi-attach_integration_audit_06093d64.plan.md`](multi-attach_integration_audit_06093d64.plan.md) (ebenfalls deprecated, nur Referenz)

---

## Prüfungsergebnisse (Ist-Zustand) — historische Diagnose

### A) Mehrfach-Anhänge: Vertrag vs. Rechnungsformular (Screenshot Danuta Woźniak / 3 PDFs)

**Symptom:** Ein Anhang zeigt Vertragsformular, Geschwister-Anhänge zeigen Rechnungsklassifizierung — obwohl Dropdown teils „Vertrag“ zeigt.

**Root-Cause-Kette (belegt im Code):**

```mermaid
flowchart TD
  attCls["attachment.extracted_classification"]
  multiGuard["rowHasMultipleAttachments?"]
  mailType["item.classification_type"]
  effective["effectiveAttachmentDocType"]
  invoiceCtx["isFullInvoiceContext"]
  formPick["Form: invoice vs contract vs generic"]

  attCls --> effective
  multiGuard -->|"ja + attCls leer"| emptyCode["code = ''"]
  multiGuard -->|"nein"| mailType
  mailType --> effective
  emptyCode --> effective
  effective --> invoiceCtx
  invoiceCtx -->|"code leer"| mailFallback["Fallback: isInvoiceClassification(mail)"]
  mailFallback --> formPick
  effective -->|"code=contract"| formPick
```

| # | Ursache | Datei | Problem |
|---|---------|-------|---------|
| **A1** | Mail-Fallback in `isFullInvoiceContext` bei leerem Anhang-Typ | [`frontend/src/pages/EmailImportWizardPage.jsx`](frontend/src/pages/EmailImportWizardPage.jsx) ~162–170 | Bei Multi-Attach liefert `effectiveAttachmentDocType` absichtlich `''`, aber `isFullInvoiceContext` fällt auf Mail-Rechnung zurück |
| **A2** | Backend list payload erbt Mail-Typ | [`backend/app/api/routes/mail_stage.py`](backend/app/api/routes/mail_stage.py) ~542–548 | `stage_code` nutzt `item.classification_type`, wenn Anhang kein `extracted_classification` hat |
| **A3** | Filename-Heuristik `fs_`/`rachunek` erzwingt Invoice-Preview | [`mail_stage.py`](backend/app/api/routes/mail_stage.py) ~545–548 | `FS 07_P_04_2026.pdf` bekommt `invoice_like=true` und `invoice_prefill`, auch wenn Klassifikation `contract` ist |
| **A4** | Mail→Anhang Sync blockiert bei Multi-Attach | [`backend/app/services/email_stage.py`](backend/app/services/email_stage.py) ~3762–3769 | Manuelle Mail-Klassifikation wird nicht pro Anhang gespiegelt |
| **A5** | Vertrags-Prefill-Felder nicht gemappt | [`email_stage.py`](backend/app/services/email_stage.py) `build_attachment_document_preview` vs. [`frontend/src/features/document-forms/otherDocForms.ts`](frontend/src/features/document-forms/otherDocForms.ts) | Backend liefert `document_number`, Frontend erwartet `contract_number` |

**Commit-Pfad ist attachment-scoped** (gut): [`_sync_invoice_documents_from_stage_item`](backend/app/services/email_stage.py) ~10031–10035 filtert nur Invoice-Anhänge; [`_sync_contract_documents_from_stage_item`](backend/app/services/email_stage.py) ~10900 filtert `expected_codes={"contract"}`. Problem ist primär **UI-Routing + Preview-Cache**, nicht Commit-Routing.

---

### B) Commit „sonstige Dokumente“ / Speicherlogik

**Exakter Fehlertext „speicherlogiken nicht definiert“:** nicht im Repo.

**Nächstliegende UX-Meldung:** [`_storage_concept_status`](backend/app/services/email_stage.py) ~841–849 → **`kein Speicherkonzept`** (rot) für `other`/`sonstiges`.

| # | Befund | Datei |
|---|--------|-------|
| **B1** | `other`/`sonstiges` nicht in `STORAGE_CONCEPT_GREEN/YELLOW` | [`email_stage.py`](backend/app/services/email_stage.py) ~685–695 |
| **B2** | `commit_document_other` existiert, wird in Batch-Commit **nicht** aufgerufen | [`commit_route.py`](backend/app/services/matchers/commit_route.py) ~38–44 vs. [`email_stage.py`](backend/app/services/email_stage.py) `_sync_non_invoice_*` ~11347 |
| **B3** | DB-Seed: `other` ohne `storage_data_table` → legacy `documents` → normalisiert zu **`documents_suscheine`** | [`seed.py`](backend/app/seed/seed.py), [`doc_type_registry.py`](backend/app/services/doc_type_registry.py) |
| **B4** | `_sync_non_invoice` bricht ab, wenn **Mail** als Rechnung klassifiziert ist — auch wenn einzelner Anhang `other` ist | [`email_stage.py`](backend/app/services/email_stage.py) ~11374–11376 |
| **B5** | `commit_for_doctype` → `commit_not_implemented:{code}` für contract/order/timesheet/bank_statement (nur invoice+scheine+documents_other direkt) | [`commit_route.py`](backend/app/services/matchers/commit_route.py) ~74 |

**Fazit:** Sonstige Dokumente haben **keinen durchgängigen Commit-Pfad** über `commit_for_doctype`; UI signalisiert fehlendes Speicherkonzept. Multi-Attach-Mails mit Rechnungs-Mail-Typ blockieren `_sync_non_invoice` komplett.

---

### C) IBAN → Bankkonto (Erwartung „29.05 im Repo“)

**Git-Fakt:** Am **30.05** Commit `3752633` („bank-checker rewire“): Step 7 nutzt `useBankAccountEnrichment` (live IBAN-Auflösung beim **Tippen**). Am **28.05** Payments/`banking_accounts`. **`extract_bank_hints_from_text` wurde nie in `master_data_batch` verdrahtet** (git `-S` leer).

| Stelle | Status |
|--------|--------|
| [`bank_lookup.py`](backend/app/services/bank_lookup.py) `extract_bank_hints_from_text` | vorhanden |
| API `GET /banking-accounts/entity-bank-hints?iban=` | vorhanden ([`banking_accounts.py`](backend/app/api/routes/banking_accounts.py) ~102–114) |
| [`Step7AddAccountForm.jsx`](frontend/src/components/mailstage/Step7AddAccountForm.jsx) | lädt Hints **ohne** `iban`-Query-Param; Prefill nur aus committed invoices |
| [`master_data_batch.py`](backend/app/forms/master_data_batch.py) ~94–99 | Step-7-Prefill = `{owner_kind, owner_id}` **ohne IBAN** |
| Rechnungsformular | **kein IBAN-Feld** in Invoice-Prefill |
| Mail-Stage Entity-Match | **kein** IBAN-Matching (anders als [`payment_bool.py`](backend/app/services/matchers/payment_bool.py)) |

**Fazit:** Regression eher **Erwartungslücke** als gelöschter Code — IBAN aus **aktuellem Anhang** fehlt in Step 7; Live-Checker nach manueller Eingabe ist da.

---

## Fix-Plan (historisch — nicht mehr aktiv)

### Phase 1 — Multi-Attach Form-Routing (P0, reproduzierbar am Screenshot)

**Scope:** [`EmailImportWizardPage.jsx`](frontend/src/pages/EmailImportWizardPage.jsx), [`mail_stage.py` API list payload](backend/app/api/routes/mail_stage.py)

1. **`isFullInvoiceContext`:** Bei `rowHasMultipleAttachments` **kein** Mail-Fallback — leerer Anhang-Typ → Dokument/Generic, nicht Rechnung (symmetrisch zu `effectiveAttachmentDocType` ~138–146).
2. **`attachmentClassificationSelectValue` und Form-Routing** auf **einen** Resolver (`effectiveAttachmentDocType`) vereinheitlichen.
3. **Backend `invoice_like`:** Wenn `extracted_classification` gesetzt und **nicht** invoice → Filename-Tokens (`fs_`, `rachunek`) ignorieren (~542–548).
4. **Backend `_attachment_classification_code`:** Bei Multi-Attach ohne Anhang-Typ **nicht** auf Mail-Typ fallen (mirror Frontend).
5. **Smoke:** 3-Anhang-Fall (1× contract, 2× ohne Klassifikation) — alle Nicht-Rechnung-Anhänge → Dokumentformular, kein `invoice_prefill` für contract.

### Phase 2 — Vertrag-Prefill korrekt (P1)

**Scope:** [`email_stage.py`](backend/app/services/email_stage.py) Preview-Build, ggf. [`contract_bool.py`](backend/app/services/matchers/contract_bool.py)

- Contract-Preview über `evaluate_for_doctype('contract')` / `contract_bool` statt generischem `document_number`.
- Feld-Mapping: `contract_number`, `issue_date`, … → [`contractFormModule`](frontend/src/features/document-forms/otherDocForms.ts).

### Phase 3 — Sonstige Dokumente Commit (P1)

**Scope:** [`commit_route.py`](backend/app/services/matchers/commit_route.py), [`email_stage.py`](backend/app/services/email_stage.py), [`seed.py`](backend/app/seed/seed.py) oder Alembic migration

1. DB: `document_types.storage_data_table = 'documents_other'` für `other`/`sonstiges`.
2. `_sync_non_invoice_documents_from_stage_item`: **attachment-scoped** — Mail-Rechnung-Typ darf `other`-Anhänge nicht blockieren; Route über `commit_for_doctype` → `commit_document_other`.
3. `_storage_concept_status`: `other` → yellow/green (Speicherkonzept vorhanden).
4. Smoke: commit eines `other`-Anhangs in Multi-Attach-Mail mit Rechnungs-Mail-Typ.

### Phase 4 — IBAN Step 7 aus Anhang-Text (P1)

**Scope:** [`master_data_batch.py`](backend/app/forms/master_data_batch.py), [`Step7AddAccountForm.jsx`](frontend/src/components/mailstage/Step7AddAccountForm.jsx)

1. In `run_step7_for_stage_item`: IBAN aus Anhang-OCR via `extract_bank_hints_from_text` → `prefill.iban` (bestes Match über alle Anhänge oder pro-Anhang-Enrichment).
2. `Step7AddAccountForm`: `entityBankHints({ iban: prefill.iban || form.iban })` + initialValues aus prefill.
3. Smoke: Anhang mit polnischer/deutscher IBAN → Step-7-Formular zeigt IBAN + aufgelöste Bankdaten ohne manuelles Tippen.

**Optional Phase 4b (separat, User-Freigabe):** IBAN-Feld im Rechnungsformular; IBAN-Entity-Match in `invoice_bool` (Payments-Parität).

---

## Abnahme-Checkliste (bindend laut Mail-Stage-Regeln)

- Multi-Attach (2+): Formularwechsel pro Anhang stabil, kein Mail-Typ-Bleed
- Attachment-Switching: Viewer + Formular bleiben am gewählten Anhang
- Commit `other`: kein `kein Speicherkonzept`, kein `commit_not_implemented`
- Step 7: IBAN aus aktuellem Scan sichtbar wenn im Text vorhanden
- Keine Änderung an frozen Classification-Pipeline Steps 1–6 Semantik (nur Preview-Routing + Commit-Wiring)

## Explizit blockiert / nicht in Scope

- Kein Refactor `build_attachment_invoice_preview` / `_build_takeover_suggestion` ohne Baseline-Review ([`mailstage-classification-engine-frozen.mdc`](.cursor/rules/mailstage-classification-engine-frozen.mdc))
- Keine neuen Fallbacks in `email_stage.py` Heuristik
- Kein Layout-Umbau EmailImportWizard (UX extend-only)
