---
name: Identity-first Mail Matching
overview: "Wir bauen den Mail-Stage-Matchingflow deterministisch um: erst Identität (E-Mail/Name), dann Prematch, dann Klassifikation mit Identitätskontext. Parallel beheben wir den OCR-/Feld-Pfad, damit die Liste konsistent befüllt wird und OCR-Analyse sichtbar wirkt."
todos:
  - id: identity-resolver
    content: Identity-first Resolver in email_stage implementieren (E-Mail zuerst, Name zweitens, Konfliktlogik) und in Run-Pipeline vorschalten
    status: completed
  - id: classification-coupling
    content: Rechnungs-Klassifikation an gelockte Identität koppeln und Überschreibpfade eliminieren
    status: completed
  - id: diagnostics-schema
    content: Diagnosefelder für Identity/Klassifikation/OCR in Model+Schema+Route ergänzen
    status: completed
  - id: wizard-ocr-state
    content: Wizard OCR/Analyze-Status und Refetch-Flow robust machen, damit Feldzahlen konsistent aktualisieren
    status: completed
  - id: realcheck-matrix
    content: Sauberen End-to-End-Realcheck mit definierter Fallmatrix durchführen und Abweichungen protokollieren
    status: completed
isProject: false
---

# Identity-First Umbau für Mail-Stage

## Zielbild
- Matching wird **deterministisch und nachvollziehbar**: zuerst Identität, danach Prematch, danach Klassifikation.
- Einträge mit klarer Identität (z. B. E-Mail exakt bei Subunternehmer) dürfen nicht mehr in widersprüchliche Auto-Pfade laufen.
- OCR/Prefill-Status wird robust und sichtbar, damit `5/23` vs. `100%`-Widersprüche aufgelöst werden.

## Neue Pipeline (Ausschlussverfahren)
```mermaid
flowchart TD
  ingest[IngestMailItem] --> identity[ResolveIdentity]
  identity --> conflict{MultiHit?}
  conflict -->|yes| review[SetNeedsReviewAndConflictReason]
  conflict -->|no| lock[LockIdentityFromEmailOrName]
  lock --> prematch[SetPrematchFields]
  prematch --> classify[ClassifyWithIdentityContext]
  classify --> ocr[AnalyzeAttachmentsAndTypedExtraction]
  ocr --> finalize[RecomputeAndExposeDiagnostics]
```

## Umsetzungsschritte
- **Schritt 1: Identity Resolver extrahieren und priorisieren** in [backend/app/services/email_stage.py](backend/app/services/email_stage.py)
  - Neue Resolver-Phase vor Klassifikation:
    - Exakter E-Mail-Treffer gegen Subunternehmer/Lieferant/Kundenkontakt.
    - Danach Namens-/Token-Treffer als sekundärer Pfad.
  - Bei **eindeutigem Treffer**: `entity_kind`, `prematch_entity_id`, `prematch_label`, `prematch_confidence`, `matching_status` direkt setzen.
  - Bei **Mehrfachtreffer**: `needs_review` + Konfliktgrund statt blindem Auto-Pick.

- **Schritt 2: Klassifikation an Identität koppeln** in [backend/app/services/email_stage.py](backend/app/services/email_stage.py)
  - Rechnungsfälle mit gelockter Identität:
    - `subunternehmer` => `subcontractor_invoice`
    - `lieferant` => `supplier_invoice`
  - Klassifikation darf gelockte Identität nicht mehr indirekt überschreiben.

- **Schritt 3: Override-/Stale-Schutz härten** in [backend/app/services/email_stage.py](backend/app/services/email_stage.py) und [backend/app/models/mail_stage.py](backend/app/models/mail_stage.py)
  - Nicht-manuelle Altwerte vor Re-Match resetten.
  - `manual_override` bleibt strikt Vorrang.
  - Zusätzliche Diagnosefelder für `identity_source`, `identity_conflict`, `classification_source`.

- **Schritt 4: API-Diagnostik erweitern** in [backend/app/api/routes/mail_stage.py](backend/app/api/routes/mail_stage.py) und [backend/app/schemas/email_stage.py](backend/app/schemas/email_stage.py)
  - Item/Attachment-Response um Diagnosefelder ergänzen, damit im UI klar ist:
    - warum gematcht/nicht gematcht,
    - ob Konflikt vorliegt,
    - ob OCR/typed extraction fertig ist.

- **Schritt 5: OCR-/Feldpfad im Wizard stabilisieren** in [frontend/src/pages/EmailImportWizardPage.jsx](frontend/src/pages/EmailImportWizardPage.jsx) und [frontend/src/lib/api.js](frontend/src/lib/api.js)
  - Analyse-Button und Auto-Analyze mit klaren Pending/Done/Error-Zuständen.
  - Nach Analyse deterministische Refetch-Kette für Attachments/Prefill.
  - Sichtbare Anzeige: `ocr_status`, `required_missing`, `validation_flags`, befüllbare Felder inkl. letzter Analysezeit/Fehler.

- **Schritt 6: Realcheck-Matrix (kein Blindflug)**
  - Sauberer Run mit Reset und dokumentierter Probegruppe:
    - E-Mail in Subunternehmerliste
    - E-Mail in Lieferantenliste
    - Mehrfachtreffer
    - Kein Treffer
  - Erwartung je Fall wird vorab festgelegt und gegen Ergebnis geprüft.

## Abnahmekriterien
- Eindeutiger E-Mail-Treffer führt konsistent zu derselben Identität und Prematch.
- Kein Fall, in dem klare Identität und Klassifikation widersprüchlich sind.
- OCR-Analyse zeigt im Wizard nachvollziehbaren Statuswechsel und aktualisierte Feldanzahl.
- Konfliktfälle sind explizit als `needs_review` markiert statt falsch auto-zugeordnet.