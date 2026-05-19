---
name: Inline-Rechnungsklassifizierung im Wizard (ohne DocumentsPage)
overview: "Wizard-only Umbau: Rechnung im Klassifizierungswizard inline anzeigen, Felder daneben automatisch befüllen (deterministic + LLM-Fallback), editierbar machen und mit Validierungs-/Kontrollschicht speichern; `https://verwaltung.askb.eu/dokumente` bzw. `frontend/src/pages/DocumentsPage.jsx` bleibt unangetastet."
todos: []
isProject: false
---

# Inline-Rechnungsklassifizierung im Wizard (ohne DocumentsPage)

## Scope-Fix (verbindlich)
- **Nicht anfassen:** [`frontend/src/pages/DocumentsPage.jsx`](/root/askb/frontend/src/pages/DocumentsPage.jsx) (`/dokumente`).
- **Anfassen (nur hierfür):**
  - [`frontend/src/pages/EmailImportWizardPage.jsx`](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx)
  - [`backend/app/api/routes/mail_stage.py`](/root/askb/backend/app/api/routes/mail_stage.py)
  - [`backend/app/services/email_stage.py`](/root/askb/backend/app/services/email_stage.py)
  - [`backend/app/schemas/email_stage.py`](/root/askb/backend/app/schemas/email_stage.py)
  - [`backend/app/services/document_invoices.py`](/root/askb/backend/app/services/document_invoices.py)
  - [`backend/app/api/routes/documents.py`](/root/askb/backend/app/api/routes/documents.py)

## Zielbild
- Im Wizard öffnet „Dokument anzeigen“ **kein isoliertes Pop-up-Formular**, sondern eine **Inline-Arbeitsfläche**:
  - links: Rechnung (PDF/Image) inline
  - rechts: strukturierte Klassifizierungsfelder mit Status (befüllt/leer/ungültig)
  - klick auf Feld springt zur Bearbeitung, leere Felder klar markiert
- Extraktion: **deterministic zuerst**, danach **immer ein LLM-Zweitpass** zur Ergänzung/Kontrolle.
- Vor Speichern: Validierung + Kontrollansicht (Confidence/Quelle pro Feld).

## Datenfluss (neu)
```mermaid
flowchart LR
  openDoc[OpenInlineDocument] --> ocrParse[DeterministicParse]
  ocrParse --> llmSecondPass[LLMSecondPass]
  llmSecondPass --> merge[MergeFieldCandidates]
  merge --> validate[FieldValidation]
  validate --> review[UserReviewInline]
  review --> save[PersistInvoiceFields]
  save --> finalize[OptionalFinalize]
```

## Umsetzungsblöcke
1. **Wizard-UI von Modal zu Inline-Workspace umbauen**
- In [`frontend/src/pages/EmailImportWizardPage.jsx`](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx):
  - bestehende Viewer-/Klassifizierungs-Interaktion in eine Inline-Zwei-Spalten-Ansicht überführen.
  - Feldliste mit Statuschips: `filled`, `empty`, `invalid`, `auto`, `llm`, `manual`.
  - Bei Klick auf Feld: editierbarer Input/Select im rechten Panel; Dokument bleibt sichtbar.

2. **Backend-Response um Feldkandidaten + Metadaten erweitern**
- In [`backend/app/services/email_stage.py`](/root/askb/backend/app/services/email_stage.py) + [`backend/app/schemas/email_stage.py`](/root/askb/backend/app/schemas/email_stage.py):
  - pro Attachment strukturierte `invoice_prefill`-Payload inkl. `field_source`, `confidence`, `validation_state`.
  - fehlende/zweifelhafte Felder explizit markieren (`needs_review`).
- In [`backend/app/api/routes/mail_stage.py`](/root/askb/backend/app/api/routes/mail_stage.py): Attachment-Endpoint liefert diese Zusatzinfos aus.

3. **Deterministic + LLM-Fallback Extraction**
- In [`backend/app/services/email_stage.py`](/root/askb/backend/app/services/email_stage.py):
  - deterministic Parser für typische Rechnungsblöcke (Rechnungsempfänger/Auftraggeber/Auftragnehmer, Rechnungsnr., Betrag, Adresse).
  - Nach deterministic immer ein LLM-Zweitpass (Kontrolle + Ergänzung).
  - Merge-Regel: deterministic bleibt Primärquelle; LLM ergänzt fehlende Felder und liefert Kontrollvorschläge.

4. **Validierung + Ergebniskontrolle vor Persistenz**
- In [`backend/app/services/document_invoices.py`](/root/askb/backend/app/services/document_invoices.py):
  - Feldvalidierungen (z. B. E-Mail, PLZ/Ort, Betrag-Format, UUID-Referenzen) zentralisieren.
  - Fehler strukturiert zurückgeben (feldgenau).
- In [`backend/app/api/routes/documents.py`](/root/askb/backend/app/api/routes/documents.py):
  - klare 400-Responses mit feldbezogenen Details.

5. **Speichern im Wizard robust machen**
- In [`frontend/src/pages/EmailImportWizardPage.jsx`](/root/askb/frontend/src/pages/EmailImportWizardPage.jsx):
  - „Speichern“ persistiert nur Wizard-Felder, zeigt feldgenaue Fehler inline.
  - „Klassifizierung abschließen“ setzt `classification_status=finalized` erst bei validem Zustand.
  - Für `finalized` gilt **strikter Modus**: möglichst alle im Wizard sichtbaren Rechnungsfelder müssen befüllt/validiert sein.

6. **Verifikation (gezielt auf deinen Painpoint)**
- Test mit der betroffenen `message_id`:
  - Rechnung inline sichtbar
  - Empfängerfelder auto-befüllt oder klar als leer markiert
  - Befüllbarkeitszähler/Feldstatus korrekt
  - manuelle Korrektur speicherbar
  - Finalisieren nur bei validen Feldern (strikter Modus: möglichst alle sichtbaren Felder)

## Abnahmekriterien
- Keine Änderung an `/dokumente`-Seite.
- Wizard zeigt Rechnung + Felder gleichzeitig (ohne Popup-Form-Zwang).
- Nutzer kann fehlende Felder direkt neben dem Dokument nachpflegen.
- Extraktion nutzt deterministic + LLM-Fallback mit nachvollziehbarer Feldquelle.
- Persistenz und Finalisierung sind validiert und reproduzierbar.