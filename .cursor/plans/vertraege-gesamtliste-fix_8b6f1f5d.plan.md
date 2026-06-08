---
name: Vertraege-Gesamtliste-Fix
overview: Add contracts/orders to Gesamtliste, create kunden/vertraege/ page, and fix A1 classification (detection failure + reclassify no-data).
todos:
  - id: file-endpoint
    content: Add GET /{id}/file endpoints to contracts_router and orders_router in documents_typed_storage.py
    status: pending
  - id: overview-extend
    content: Extend documents_overview.py to include documents_contracts and documents_orders in list_documents_overview()
    status: pending
  - id: api-client
    content: Add contractsApi to frontend/src/lib/api.js
    status: pending
  - id: contracts-page
    content: Create frontend/src/pages/DocumentsContractsPage.jsx with list, filter chips, and inline file view
    status: pending
  - id: overview-page-options
    content: Add contract/order to ENTITY_KIND_OPTIONS and ENTITY_KIND_LABELS in DocumentsOverviewPage.jsx
    status: pending
  - id: nav-router
    content: Add kunden/vertraege to navigation.js and router.jsx
    status: pending
  - id: a1-detection
    content: Fix A1 detection in subscheine_bool.py - add reversed "a1 zaświadczenie" + ZUS URL + institution signals to _CERT_TYPE_LABELS and fast-path
    status: pending
  - id: a1-reclassify-fallback
    content: Add live schein-extraction fallback in build_attachment_document_preview (email_stage.py) when schein fields missing from cache
    status: pending
isProject: false
---

# Verträge + Bestellungen: Gesamtliste-Fix + kunden/vertraege/ Seite

## Root Cause

`DE_TBM_KW10.pdf` was committed and **is** in `documents_contracts` (1 row, stored as `20260308_ehs_terms_...pdf`). 5 orders sit in `documents_orders`. Both are invisible because:

1. `documents_overview.list_documents_overview()` only UNION-queries `Document` + `DocumentInvoice` — never touches `documents_contracts` or `documents_orders`.
2. No `kunden/vertraege/` page exists in the frontend.
3. No file-serve endpoint exists for `documents-contracts` or `documents-orders`.

## Architecture Diagram

```mermaid
flowchart TD
    FE_OV[Gesamtliste\n/dokumente] -->|GET /documents/overview| OV[documents_overview.py]
    OV --> D[documents table]
    OV --> INV[documents_invoices table]
    OV -.->|MISSING TODAY| CON[documents_contracts table]
    OV -.->|MISSING TODAY| ORD[documents_orders table]

    FE_KV[kunden/vertraege\nNEW PAGE] -->|GET /documents-contracts| CAPI[contracts_router]
    CAPI --> CON
    CAPI -.->|MISSING: file endpoint| FILE[GET contracts/id/file]
```

## Scope

- Allowed: `backend/app/services/documents_overview.py`, `backend/app/api/routes/documents_typed_storage.py`, `frontend/src/lib/api.js`, `frontend/src/pages/DocumentsContractsPage.jsx` (NEW), `frontend/src/pages/DocumentsOverviewPage.jsx`, `frontend/src/app/navigation.js`, `frontend/src/app/router.jsx`
- `navigation.js` and `router.jsx` are protected but explicitly authorized by user request for `kunden/vertraege/`

## Changes

### 1. Backend — file serve endpoint (`documents_typed_storage.py`)

Add `GET /{contract_id}/file` to `contracts_router` (and same for `orders_router`):
```python
@contracts_router.get("/{contract_id}/file")
def get_contract_file(contract_id: UUID, db=Depends(get_db), _=Depends(get_current_user_from_bearer_or_query)):
    row = db.get(DocumentContract, contract_id)
    if not row or row.deleted_at:
        raise HTTPException(404)
    if not row.file_path or not Path(row.file_path).exists():
        raise HTTPException(404, "File missing")
    return FileResponse(row.file_path, media_type=row.mime_type or "application/pdf",
                        filename=row.original_filename or row.new_filename)
```

### 2. Backend — extend Gesamtliste (`documents_overview.py`)

Add two serializers and extend `list_documents_overview()`:
- `_serialize_contract_row(db, row: DocumentContract)` → `entity_kind="contract"`, `display_title=contract_name or original_filename`, `file_route=f"/documents-contracts/{row.id}/file"`, `detail_route="/kunden/vertraege"`, owner resolved from `sender_type/sender_reference_id`
- `_serialize_order_row(db, row: DocumentOrder)` → `entity_kind="order"`, same pattern, `detail_route="/kunden"` (no orders page yet)
- In `list_documents_overview()`: import `DocumentContract`, `DocumentOrder`, query both tables, append to `items[]`, apply same q/owner/entity_kind filters

Import additions at top of `documents_overview.py`:
```python
from app.models.document_contract import DocumentContract
from app.models.document_order import DocumentOrder
```

### 3. Frontend — `api.js`

Add `contractsApi`:
```js
export const contractsApi = {
  list: (params = {}) => api.get('/documents-contracts', { params }).then(r => r.data),
  getFile: (id) => api.get(`/documents-contracts/${id}/file`, { responseType: 'blob' })
    .then(r => ({ blob: r.data, contentType: r.headers?.['content-type'] || '' })),
}
```

### 4. Frontend — new `DocumentsContractsPage.jsx`

New file at `frontend/src/pages/DocumentsContractsPage.jsx`. Modeled after `DocumentsInvoicesPage.jsx`:
- `useQuery` on `contractsApi.list()`
- Columns: Subtyp (label mapping), Dateiname (original_filename), Vertragsnr., Projektnr., Datum, Vertragspartner, Datei
- Inline file view via `DocumentViewSwitcher` with `fileBlobLoader = (id) => contractsApi.getFile(id)`
- Filter chips for `contract_subtype`

Subtype label map (same as `_CONTRACT_SUBTYPE_CODES` in commit_contract.py):
```js
const SUBTYPE_LABELS = {
  werkvertrag: 'Werkvertrag', rahmenvertrag: 'Rahmenvertrag',
  nda: 'NDA', contract_amendment: 'Nachtrag', ehs_terms: 'EHS-Bedingungen',
  equipmentliste: 'Equipmentliste', agb_subcontractor: 'AGB SU', workpackage: 'Arbeitspaket',
}
```

### 5. Frontend — `DocumentsOverviewPage.jsx`

Add to `ENTITY_KIND_OPTIONS`:
```js
{ value: 'contract', label: 'Vertrag' },
{ value: 'order', label: 'Bestellung' },
```
Add to `ENTITY_KIND_LABELS`:
```js
contract: 'Vertrag', order: 'Bestellung'
```

### 6. Frontend — `navigation.js` (user-authorized)

Under `kunden.children`, add:
```js
{ to: '/kunden/vertraege', label: 'Verträge' },
```

### 7. Frontend — `router.jsx` (user-authorized)

```js
import { DocumentsContractsPage } from '../pages/DocumentsContractsPage'
// ...
{ path: 'kunden/vertraege', element: <DocumentsContractsPage /> },
```

---

## Part B — A1 Classification Hardening

### Root Cause (A1)

Two separate bugs:

**Bug 1 — Detection fails for real ZUS A1 documents.**
`subscheine_bool._detect_cert_type` and `_CERT_TYPE_LABELS` check for `"zaświadczenie a1"` (noun then label), but the actual ZUS A1 document title is `"A1 Zaświadczenie o ustawodawstwie"` (label FIRST). This mismatch causes the A1 fast-path to never fire, so the document falls through to whatever wins on the mail level (often misclassified as invoice).

Unique, unmistakable A1 signals that are NEVER on invoices:
- `"a1 zaświadczenie"` — reversed form of the document title
- `"zaświadczenie o ustawodawstwie"` — partial title (only on A1)
- `"www.zus.pl/a1"` — ZUS URL on every page
- `"zus/dp-a/"` — ZUS form reference number pattern
- `"zakład ubezpieczeń społecznych"` — ZUS institution name
- `"koordynacja systemów zabezpieczenia społecznego"` — EU coordination header

**Bug 2 — Reclassify to A1 returns empty form.**
`build_attachment_document_preview` reads `valid_from`/`valid_until` from `extracted_features`. If the document was initially misclassified as invoice, those schein-specific features were never written. Unlike orders/contracts (which got a live fallback in the previous plan), schein types have no live fallback path.

### 8. Backend — A1 signals in `subscheine_bool.py`

Extend the A1 entry in `_CERT_TYPE_LABELS`:
```python
("a1_certificate", (
    "a1-bescheinigung", "a1 bescheinigung", "formularz a1", "a1-formular",
    "formular a1", "certificate a1", "zaświadczenie a1",
    # NEW: reversed title order as it appears in ZUS-issued documents
    "a1 zaświadczenie",
    "zaświadczenie o ustawodawstwie",
    # NEW: unique ZUS identifiers - never appear on invoices
    "www.zus.pl/a1",
    "zus/dp-a/",
    "zakład ubezpieczeń społecznych",
    "koordynacja systemów zabezpieczenia społecznego",
)),
```

Extend the fast-path in `_detect_cert_type` to include the new reversed + ZUS signals:
```python
_A1_FAST_SIGNALS = frozenset({
    "formularz a1", "formular a1", "zaświadczenie a1",
    # reversed title order
    "a1 zaświadczenie", "zaświadczenie o ustawodawstwie",
    # unique ZUS markers
    "www.zus.pl/a1", "zus/dp-a/", "zakład ubezpieczeń społecznych",
    "koordynacja systemów zabezpieczenia społecznego",
})
# In _detect_cert_type:
if locked_a1 or any(sig in lower for sig in _A1_FAST_SIGNALS):
    return "a1_certificate", "a1_form"
```

### 9. Backend — live schein fallback in `email_stage.py`

In `build_attachment_document_preview`, after the existing `prefill` dict is built and before the `return`, add:
```python
# Live fallback for schein types when cache is empty (e.g. after misclassification)
if doc_type in SU_SCHEINE_DOC_CODES and not any(str(v or "").strip() for v in prefill.values()):
    try:
        from sqlalchemy.orm.session import object_session
        _db = object_session(attachment)
        live = _attachment_matcher_accepted_fields(item=item_ref, att=attachment,
                                                   doc_type_code=doc_type, db=_db)
        for k in ("valid_from", "valid_until", "issue_date", "document_number", "issuer_name"):
            if str(live.get(k) or "").strip():
                prefill[k] = live[k]
    except Exception:
        pass
```

This mirrors the live fallback added for orders/contracts in the previous plan.
