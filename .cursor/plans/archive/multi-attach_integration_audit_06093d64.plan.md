---
name: Multi-Attach Integration Audit
status: deprecated
deprecated: true
deprecated_at: "2026-05-25"
deprecated_reason: "Abgeleitetes Audit zum deprecated Plan multi-attach_form_commit_iban; nur historische Referenz."
supersedes:
  - path: .cursor/plans/archive/multi-attach_form_commit_iban_7e143e17.plan.md
    scope: "Quell-Diagnose (deprecated)"
overview: "DEPRECATED — Code-Integrations-Audit zum Multi-Attach-Plan. Nur Referenz, keine aktiven Todos."
todos:
  - id: audit-p1-routing
    content: "Phase 1 offen: isFullInvoiceContext, _attachment_classification_code, invoice_like-Guard, Multi-Attach-Smoke"
    status: cancelled
  - id: audit-p3-other
    content: "Phase 3 offen: _storage_concept_status für other + attachment-scoped other-Commit ohne Mail-Rechnung-Block"
    status: cancelled
  - id: audit-p4-iban
    content: "Phase 4 offen: extract_bank_hints_from_text in master_data_batch + Step7AddAccountForm iban-Param"
    status: cancelled
  - id: audit-p2-done
    content: "Phase 2 weitgehend erledigt: build_attachment_contract_preview + contract_number Mapping — optional Multi-Attach-Smoke"
    status: cancelled
isProject: false
---

# DEPRECATED — Multi-Attach / Other-Commit / IBAN — Integrations-Status

> **Deprecated (2026-05-25).** Nur historische Code-Prüfung zum Plan [`multi-attach_form_commit_iban_7e143e17.plan.md`](multi-attach_form_commit_iban_7e143e17.plan.md) (ebenfalls deprecated).

Quelle: archiviert unter `.cursor/plans/archive/`  
Plan-Todos: alle **cancelled**.

---

## Gesamtübersicht

| Phase | Thema | Status | Anteil |
|-------|--------|--------|--------|
| **P1** | Multi-Attach Form-Routing | **Teilweise / Kernlücken offen** | ~25 % |
| **P2** | Vertrag-Prefill | **Weitgehend integriert** | ~85 % |
| **P3** | Sonstige Dokumente Commit | **Teilweise / kritischer Blocker** | ~55 % |
| **P4** | IBAN Step 7 aus Anhang | **Nicht integriert** | ~10 % |

```mermaid
flowchart LR
  subgraph done [Vorhanden im Code]
    contractPreview["build_attachment_contract_preview"]
    commitOther["commit_document_other + commit_route"]
    dbOther["documents_other Seed + Migration 0131"]
    effAttType["effectiveAttachmentDocType Multi-Guard"]
  end
  subgraph open [Noch offen laut Plan]
    invoiceFallback["isFullInvoiceContext Mail-Fallback"]
    mailBlock["_sync_non_invoice Mail-Rechnung-Block"]
    storageRed["other = kein Speicherkonzept"]
    ibanStep7["extract_bank_hints → Step7"]
  end
```

---

## Phase 1 — Multi-Attach Form-Routing (P0)

**Teilweise vorhanden, Kern-Bug unverändert.**

### Was schon da ist

- [`EmailImportWizardPage.jsx`](frontend/src/pages/EmailImportWizardPage.jsx) ~152–160: `effectiveAttachmentDocType` gibt bei Multi-Attach **ohne** Anhang-Klassifikation absichtlich `''` zurück (nicht Mail-Typ).
- `NON_INVOICE_DOC_CODES` enthält `contract`, `other`, etc. (~130–140).
- `attachmentClassificationSelectValue` mappt leeren Code auf `'other'` (~1986–1990) — betrifft **Dropdown**, nicht Form-Routing.

### Was **nicht** umgesetzt ist (Plan-Ursachen A1–A4)

| Plan-Punkt | Ist-Zustand | Datei |
|------------|-------------|-------|
| **A1** Kein Mail-Fallback in `isFullInvoiceContext` bei Multi-Attach | **Offen:** leerer Anhang-Code → Fallback auf Mail-Rechnung | [`EmailImportWizardPage.jsx`](frontend/src/pages/EmailImportWizardPage.jsx) ~176–184 |
| **A2** Backend `_attachment_classification_code` ohne Mail-Fallback bei Multi-Attach | **Offen:** fällt auf `item.classification_type` zurück | [`email_stage.py`](backend/app/services/email_stage.py) ~232–244 |
| **A3** `invoice_like` Filename-Heuristik bei gesetztem Nicht-Invoice-Typ ignorieren | **Offen:** `fs_`/`rachunek` triggern weiterhin `invoice_like` | [`mail_stage.py`](backend/app/api/routes/mail_stage.py) ~544–551 |
| **A4** Mail→Anhang-Sync bei Multi-Attach | **Unverändert:** Sync nur wenn `not multi_attachment` | [`email_stage.py`](backend/app/services/email_stage.py) ~4011–4018 |
| **Smoke 3-Anhang-Fall** | **Fehlt:** kein Script unter `backend/scripts/` | — |

---

## Phase 2 — Vertrag-Prefill (P1)

**Weitgehend integriert** — Plan-Punkt A5 (Feld-Mapping) ist adressiert.

---

## Phase 3 — Sonstige Dokumente Commit (P1)

**Infrastruktur da, End-to-End-Lücke bei Multi-Attach + Rechnungs-Mail** (B1, B4 offen).

---

## Phase 4 — IBAN Step 7 aus Anhang (P1)

**Praktisch nicht integriert.**

---

## Empfohlene Umsetzungsreihenfolge (wenn fortgesetzt — nur via neue Einzelpläne)

1. **P1 Frontend + Backend List** — `isFullInvoiceContext`, `_attachment_classification_code`, `invoice_like`-Guard
2. **P3 B4 + B1** — attachment-scoped `other`-Commit + Storage-Ampel
3. **P4** — IBAN aus OCR in `master_data_batch` + `Step7AddAccountForm`
4. **Smokes** — 3-Anhang-Routing, other-commit, IBAN-prefill
