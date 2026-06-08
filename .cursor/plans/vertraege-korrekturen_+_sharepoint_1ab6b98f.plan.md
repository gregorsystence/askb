---
name: Vertraege-Korrekturen + Sharepoint
overview: Behebt sechs Bugs (file_exists, owner_kind Filter, Verträge-Seite ohne Bestellungen, falsch klassifizierte Dokumente, Contract-Prefill ohne Text, Volltext-Transfer) und erweitert die Sharepoint-Ablagestruktur für Vertragstypen inkl. NDA.
todos:
  - id: file-exists-fix
    content: "Part A: file_exists + sharepoint_status in _serialize_row (documents_typed_storage.py)"
    status: pending
  - id: owner-kind-alias
    content: "Part B: owner_kind alias mapping in documents_overview.py"
    status: pending
  - id: contracts-page-orders
    content: "Part C: ordersApi in api.js + Bestellungen in DocumentsContractsPage.jsx einbinden"
    status: pending
  - id: data-correction-script
    content: "Part D: fix_wrong_orders_to_contracts.py schreiben und ausführen"
    status: pending
  - id: sharepoint-subtype-folder
    content: "Part E: Subtyp-Unterordner in _sharepoint_contract_customer_target (inkl. NDA)"
    status: pending
  - id: contract-prefill-text
    content: "Part F: Volltext + contract_extraction Staleness-Fix in email_stage.py + mail_stage.py API"
    status: pending
isProject: false
---

# Verträge-Korrekturen + Sharepoint-Struktur

## Diagnose (Root Causes)

**Bug 1 — "Datei fehlt" auf Verträge-Seite**: `_serialize_row` in [`documents_typed_storage.py`](backend/app/api/routes/documents_typed_storage.py) liefert kein `file_exists`-Feld — `DocumentsContractsPage.jsx` zeigt daher immer "Fehlt". Die Datei existiert auf Disk.

**Bug 2 — Gesamtliste zeigt Verträge/Bestellungen nicht bei Filter**: [`documents_overview.py`](backend/app/services/documents_overview.py) filtert Verträge/Bestellungen mit `where sender_type == "contractor"`, aber contracts/orders nutzen `"subunternehmer"/"kunde"` als Wert.

**Bug 3 — Verträge-Seite zeigt keine Bestellungen**: [`DocumentsContractsPage.jsx`](frontend/src/pages/DocumentsContractsPage.jsx) holt nur `/documents-contracts`, nicht `/documents-orders`.

**Bug 4 — Falsch klassifizierte Dokumente in `documents_orders`**: Drei Dokumente aus der Mail 856403ea (Exentec) wurden als `purchase_order` committed, obwohl sie Vertragstypen sind. Ursache: Mail-Level-Klassifikation `purchase_order` wurde im Batch für alle Anhänge übernommen.
- `Bischoff_Kai_WV_Infineon_WP_Drains_CKE_2026_ref1_sig.pdf` → sollte `werkvertrag` sein
- `ASKB_Workpackage_Drains_CKE_ref1.pdf` → sollte `workpackage` sein
- `Equipmentliste.pdf` → sollte `equipmentliste` sein
- `IFD_M4_EHS_Protokoll_2026_KW23.pdf` → sollte `ehs_terms` sein

Alle vier sind bereits in Sharepoint unter `Nachunternehmer/Michal Bis/bestellungen/` (falsch).

## Part A — Bug-Fix: `file_exists` + Sharepoint-Status in List-API

**Datei**: [`backend/app/api/routes/documents_typed_storage.py`](backend/app/api/routes/documents_typed_storage.py)

In `_serialize_row` für contracts:
```python
from pathlib import Path
import json
_notes = json.loads(row.notes or "{}") if row.notes else {}
"file_exists": bool(row.file_path and Path(row.file_path).exists()),
"sharepoint_status": _notes.get("sharepoint_copy_status") or "pending",
"sharepoint_web_url": _notes.get("sharepoint_web_url"),
```
Analog für orders.

## Part B — Bug-Fix: owner_kind Alias in Gesamtliste

**Datei**: [`backend/app/services/documents_overview.py`](backend/app/services/documents_overview.py)

Alias-Map vor den Contract/Order-Queries:
```python
_OWNER_KIND_ALIAS = {"contractor": "subunternehmer", "customer": "kunde", "supplier": "lieferant"}
eff_owner = _OWNER_KIND_ALIAS.get(wanted_owner, wanted_owner)
# dann con_stmt.where(DocumentContract.sender_type == eff_owner)
```

## Part C — Verträge-Seite: Bestellungen einbinden

**Dateien**: [`frontend/src/lib/api.js`](frontend/src/lib/api.js), [`frontend/src/pages/DocumentsContractsPage.jsx`](frontend/src/pages/DocumentsContractsPage.jsx)

- `ordersApi` zu `api.js` hinzufügen (analog zu `contractsApi`)
- `DocumentsContractsPage.jsx`: zwei parallele `useQuery` (contracts + orders), merge + sort nach `created_at`
- Tabelle zeigt Typ-Spalte zur Unterscheidung (Vertrag vs. Bestellung)
- Sharepoint-Status Badge aus `row.sharepoint_status`

## Part D — Datenkorrektur: Falsche Orders → Contracts

**Datei**: NEU `backend/scripts/fix_wrong_orders_to_contracts.py`

Script verschiebt 4 Dokumente (per ID):
- IDs: `47b626d0` (Equipmentliste), `2796bf1e` (Bischoff WV), `69012cd6` (ASKB Workpackage), `b2d7e503` (IFD EHS)
- INSERT in `documents_contracts` mit korrektem `contract_subtype` und `sender_type=kunde, sender_reference_id=d60bb845` (Exentec)
- Lokale Datei kopieren: von `bestellungen/kunde/` nach `contracts/customers/`
- `sharepoint_copy_status = "pending"` setzen (für späteres Re-Upload)
- DELETE aus `documents_orders`

Mapping:
- `2796bf1e` → `contract_subtype = werkvertrag`
- `69012cd6` → `contract_subtype = workpackage`
- `47b626d0` → `contract_subtype = equipmentliste`
- `b2d7e503` → `contract_subtype = ehs_terms`

## Part E — Sharepoint: Subtyp-Unterordner (inkl. NDA)

**Datei**: [`backend/app/services/email_stage.py`](backend/app/services/email_stage.py) — nur `_sharepoint_contract_customer_target`

Gewünschte Struktur: `\Verträge\{Year}\{CustomerName}\{SubtypeOrdner}\`

```python
_CONTRACT_SP_SUBTYPE_FOLDER = {
    "werkvertrag": "Werkvertrag",
    "workpackage": "Bestellungen",
    "equipmentliste": "Anhaenge",
    "ehs_terms": "EHS",
    "nda": "NDA",
    "rahmenvertrag": "Rahmenvertrag",
    "contract_amendment": "Nachtraege",
    "agb_subcontractor": "AGB",
}
```

`_sharepoint_contract_customer_target` bekommt optionalen `contract_subtype`-Parameter und erstellt den Subordner darunter. Caller `_try_sharepoint_copy_for_contract_row` übergibt `contract.contract_subtype`.

Die Funktion liest bereits `settings.sharepoint_contract_customer_url` (`SHAREPOINT_CONTRACT_CUSTOMER_URL` in `.env`) — das ist dieselbe Variable. Aktuell leer (`""`) → User muss `SHAREPOINT_CONTRACT_CUSTOMER_URL=<Verträge-Root-URL>` in `.env` setzen. Sobald gesetzt, läuft der Sync automatisch über den bestehenden Background-Job.

## Part F — Contract-Prefill: Volltext + Staleness-Fix

**Root Causes (zwei separate Bugs):**

**Bug F1 — Volltext nie im Form**: `CONTRACT_PREFILL_FIELDS` in `email_stage.py` enthält `document_text_german` und `document_text_original` nicht. Der Text liegt in Features als `invoice_text_german`/`invoices_text_original`.

**Bug F2 — Initiale Form leer bei fehlendem `contract_extraction`**: `Werkvertrag_BASF_20260226_signed.pdf` und ähnliche Dokumente haben kein `contract_extraction` in `extracted_features` (z.B. weil bei der ersten Analyse kein Fehler aufgetreten ist aber `contract_extraction` nicht persistiert wurde). Der Live-Fallback in `build_attachment_contract_preview` läuft zwar, schreibt aber nicht zurück → beim nächsten Load wieder leer. Erst nach expliziter Neuklassifizierung wird `contract_extraction` persistiert.

**Fixes:**

**F1 — Volltext-Fix** in `build_attachment_contract_preview` (`email_stage.py`):
```python
# Volltext aus den OCR-/Translation-Features in das Prefill mappen
text_de = (
    features.get("invoice_text_german")
    or features.get("translation_text_de")
    or ""
)
text_orig = features.get("invoices_text_original") or ""
# In _pick() fallback oder direkt nach prefill-Erstellung:
prefill["document_text_german"] = text_de or None
prefill["document_text_original"] = text_orig or None
```
`CONTRACT_PREFILL_FIELDS` um `"document_text_german"` und `"document_text_original"` ergänzen (oder Text-Felder separat nach der `_pick()`-Schleife setzen).

**F2 — Staleness-Fix** in `_build_stage_attachment_list_payload` (`mail_stage.py`):

Nach der Initialisierung von `document_preview = cached_document`, einen Contract-Staleness-Check einfügen (analog zu `preview_cache_stale` für Invoices):

```python
contract_like = stage_code in CONTRACT_DOC_TYPE_CODES
contract_preview_stale = (
    contract_like
    and r.ocr_status == "done"
    and not (cached_document.get("prefill") or {})
    and not lite
)
if contract_preview_stale:
    try:
        document_preview = build_attachment_document_preview(item, r)
        # Persistieren damit nächster Load aus Cache kommt:
        features = dict(r.extracted_features or {})
        features["document_preview_cached"] = document_preview
        r.extracted_features = features
        db.add(r)
        db.flush()
    except Exception:
        pass
```

**Betroffene Dateien:**
- [`backend/app/services/email_stage.py`](backend/app/services/email_stage.py) — `CONTRACT_PREFILL_FIELDS` + `build_attachment_contract_preview`
- [`backend/app/api/routes/mail_stage.py`](backend/app/api/routes/mail_stage.py) — `_build_stage_attachment_list_payload` Contract-Staleness

## Reihenfolge der Ausführung

1. Part A (file_exists fix) → sofort sichtbar nach Restart
2. Part B (owner_kind filter fix)
3. Part C (Verträge-Seite erweitern)
4. Part D (Datenkorrektur-Script ausführen)
5. Part E (Sharepoint Subtyp-Ordner inkl. NDA)
6. Part F (Volltext + Staleness-Fix Contract-Prefill)
7. Smoke: Gesamtliste + Verträge-Seite + Werkvertrag-Form prüfen