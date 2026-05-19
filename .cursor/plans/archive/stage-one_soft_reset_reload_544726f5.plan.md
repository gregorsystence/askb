---
name: Stage-One Soft Reset Reload
overview: Stabilisiert Stage-One ohne Datenverlust durch Soft-Reset, vollständige Re-Klassifizierung und robustes Handling fehlender Dateien inkl. Re-Download/Broken-Status.
todos:
  - id: fix-nonunique-queries
    content: Nicht-eindeutige Stage-Abfragen duplikatfest machen und scalar_one_or_none-Kollisionen beseitigen.
    status: completed
  - id: add-soft-reset
    content: Soft-Reset Endpoint + Service einführen (ohne Datenlöschung, nur Zustände/Neuberechnung).
    status: completed
  - id: full-reclassify-run
    content: Gesamten Reclassify-Lauf für alle Stage-Items implementieren/erweitern.
    status: completed
  - id: repair-or-broken
    content: Fehlende Dateien per Re-Download reparieren, sonst als broken markieren und sichtbar halten.
    status: completed
  - id: ui-tracking-panel
    content: Stage-One Tracking-/Diagnosefeld im Frontend ergänzen inkl. Aktionen.
    status: completed
  - id: verify-smoke-flow
    content: End-to-end Verifikation mit Soft-Reset, Repair, Reclassify und UI-Checks durchführen.
    status: completed
isProject: false
---

# Stage-One Soft-Reset und Re-Klassifizierung

## Ziel
- Keine Löschung von Stage-Daten.
- Vollständige Neu-Klassifizierung aller Stage-Items unabhängig von vorhandenen Einträgen.
- Fehlende/kaputte Dateien werden aktiv repariert (Re-Download) oder klar als `broken` markiert und in der Liste sichtbar gehalten.
- Der Fehler `Multiple rows were found when one or none was required` wird an der Quelle beseitigt.

## Umsetzungsplan

### 1) Duplikatfeste Query-Logik im Stage-Service
- In [backend/app/services/email_stage.py](backend/app/services/email_stage.py) alle Stellen mit potentiell nicht-eindeutigen Treffern prüfen und von `scalar_one_or_none()` auf robuste Patterns umstellen (`exists()`, `first()`, `limit(1)`), insbesondere bei Hash-/Bestandsabfragen.
- Ziel: Mehrfachtreffer führen nicht mehr zu Laufzeitabbruch, sondern zu deterministischem Verhalten.

### 2) Soft-Reset-Endpoint (ohne Datenlöschung)
- In [backend/app/services/email_stage.py](backend/app/services/email_stage.py) einen Soft-Reset-Flow ergänzen:
  - `processing_state` für offene/neu zu bewertende Items auf `staged` normalisieren.
  - Matching-/OCR-Metadaten für Recompute freigeben, ohne Attachments/Rows zu löschen.
- In [backend/app/schemas/email_stage.py](backend/app/schemas/email_stage.py) Request/Response-Schema für Soft-Reset ergänzen.
- In [backend/app/api/routes/mail_stage.py](backend/app/api/routes/mail_stage.py) Endpoint bereitstellen (z. B. `POST /mail-stage/reset-soft`).

### 3) Vollständiger Reclassify-Run über alle Stage-Items
- Bestehenden Reclassify-/Enrichment-Job in [backend/app/services/email_stage.py](backend/app/services/email_stage.py) so erweitern, dass:
  - alle Stage-Items reklassifiziert werden (nicht nur queued OCR),
  - Matching-Gründe neu berechnet werden,
  - Statuszähler (`processed/failed/remaining`) nachvollziehbar zurückgegeben werden.
- API in [backend/app/api/routes/mail_stage.py](backend/app/api/routes/mail_stage.py) auf diesen Gesamtlauf ausrichten.

### 4) Fehlende Dateien: Re-Download zuerst, dann `broken`
- In [backend/app/services/email_stage.py](backend/app/services/email_stage.py):
  - Beim Dateizugriff zunächst Existenz prüfen.
  - Falls Datei fehlt: Re-Download aus Graph versuchen.
  - Wenn Re-Download fehlschlägt: Attachment mit stabilem Fehlerflag markieren (z. B. `ocr_status=failed` + `analysis_flags`/`file_missing_broken`).
- Wichtig: Item bleibt in `staged` sichtbar und blockiert nicht den kompletten Lauf.

### 5) Tracking-Feld in Stage-One UI
- In [frontend/src/pages/EmailImportWizardPage.jsx](frontend/src/pages/EmailImportWizardPage.jsx):
  - sichtbares Tracking-/Diagnosefeld ergänzen (Job-Status, letzte Fehler, broken-Dateien pro Zeile).
  - CTA-Buttons für „Soft-Reset“, „Bulk Reclassify“, „Repair Missing Files“ sauber gruppieren.
- In [frontend/src/lib/api.js](frontend/src/lib/api.js) passende API-Methoden ergänzen.

### 6) Sichtbarkeitsregeln absichern
- Stage-Liste bleibt strikt `processing_state=staged`.
- Archiv bleibt `matched_confirmed/committed`.
- Bei Fehlern (`broken`) bleibt Eintrag in Stage sichtbar statt „zu verschwinden“.

### 7) Verifikation + Runbook
- Reihenfolge:
  1. Soft-Reset ausführen
  2. Repair Missing Files starten
  3. Voll-Reclassify starten
  4. UI prüfen (Items sichtbar, Tracking klar, keine diffusen Abbrüche)
- Smoke:
  - Stage list lädt ohne Abbruch
  - Kein `Multiple rows were found...`
  - Broken-Dateien werden explizit angezeigt
  - Reclassify-Runde liefert stabile Counter