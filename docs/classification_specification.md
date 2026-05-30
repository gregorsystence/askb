# Klassifikationsspezifikation — Mail-/Dokumentenverarbeitung

> Status: **ENTWURF — wartet auf Freigabe.** Rein fachliche Spezifikation.
> Keine Implementierung, keine Migration, keine Refactorings, keine Codeänderung.
> Erstellt nach read-only Systemabgleich gegen den eingecheckten Stand (`b2b3eb3`).

## Grundregel (Achsentrennung)

> **Mailtyp ≠ Dokumenttyp ≠ Entität ≠ Extraktionsprofil.**

Vier unabhängige Achsen, die getrennt bewertet und erst danach kombiniert werden:

| Achse | Frage | IST-Ort im Code |
|---|---|---|
| **A — Mail-Kommunikationstyp** | Welche Art Mail? (Container-Kontext) | `email_bool.resolve_message_classification` |
| **B — Dokumenttyp / -familie** | Welches Dokument liegt pro Anhang vor? | `classify_attachment_after_text` → `evaluate_for_doctype` |
| **C — Entität & Rolle** | Wer ist beteiligt, in welcher Rolle? | `apply_identity_first_resolution` (UNION-Email) |
| **D — Extraktionsprofil** | Welche Felder werden je Dokumenttyp gespeichert? | `*_bool.evaluate` → `Decision.accepted_fields` |

**Kernprinzip:** Mail-/Subject-/Body-Signale sind **Evidence** und dürfen die Anhang-Klassifizierung **stützen** (Kohärenz), aber **niemals linear überschreiben**. Kein Last-write-wins. Alle Signale werden gesammelt und in einer **Scorecard pro Kandidat** bewertet.

---

# TEIL 0 — Systemabgleich (IST-Zustand)

Damit die Spec nicht an der Realität vorbeigeht: das ist der gemessene Code-Stand.

## 0.1 Pipeline IST

```
Mailread → Textread (text-first, OCR nur ohne Text)
  → Mail-Klassifizierung (resolve_message_classification)
  → Entity/Identity-Match (apply_identity_first_resolution, UNION-Email P1)
  → Attachment-Klassifizierung je Anhang (classify_attachment_after_text → evaluate_for_doctype)
  → Validierung/Arbitration (validate_classification_candidate, arbitrate_doc_type_signals)
  → Stage-1-Liste (UX, User korrigiert)
  → Commit (separater Engine: commit_for_doctype)
```

## 0.2 Dokumenttyp-Inventar (40 Codes, Familien IST nur implizit)

Es gibt **keine** DB-Spalten `document_family` / `subtype_of` / `parent_code`. Familien sind heute nur implizit über `storage_data_table`-Gruppierung und `doc_type_registry.py`.

| Implizite Familie | Codes | Storage |
|---|---|---|
| Rechnung | `subcontractor_invoice`, `supplier_invoice`, `ausgangsrechnung`, `mahnung` | `documents_invoices` |
| Rechnungsanhang | `invoice_attachment` | `documents_invoices_attachments` |
| Sub-Scheine/Nachweise | `a1`, `welder_pass`, `forklift_license`, `lift_platform_license`, `first_aid_certificate`, `insurance`, `trade_registration`, `tax_certificate`, `other_proof`, `su_scheine` | `documents_suscheine` |
| Bestellung | `purchase_order`, `order_attachment` | `documents_orders` / `documents_suscheine` |
| Vertrag | `contract`, `contract_attachment` | `documents_contracts` / `documents_suscheine` |
| Stunden | `customer_timesheet`, `subcontractor_timesheet` | `documents_timesheets` |
| Bank | `bank_statement` | `documents_bank_statements` |
| Projekt/Kunde | `construction_plan`, `abnahmeprotokoll`, `projektdaten`, `bilder` | `documents_projects` |
| Datei/Sonstiges | `other`, `audio_message`, `mp3`, `audinachricht` | `documents_suscheine` / `documents_other` |
| Mail-Buckets (`email*`) | `emailcustomers`, `emailsuppliers`, `emailcontractors`, `emailteam`, `emailnewsletter`, `abwesenheitsnotiz`, `email_rechnungen`, `email_bestellungen`, `email_organisation`, `email_stundenabrechnung` | `documents_email` |

`allowed_entity_kinds` pro Code ist bereits gepflegt (z. B. `a1 → [subunternehmer]`, `ausgangsrechnung → [mandant, kunde]`). **Dieser Match (entity_kind × storage_data_table) ist die verbindliche Selektionsreferenz** und Achse C↔B-Verknüpfung.

## 0.3 Buzzword-Schema IST (`document_value_buzzwords`)

| Spalte | Bedeutung |
|---|---|
| `field_key` | Semantische Rolle. `doc_type_{code}` = Klassifizierung; `doc_type_required_{code}` = Pflichtsignal; sonst = Feld-Extraktion (`invoice_nr`, `order_number`, …) |
| `locale` | Sprachhinweis (`de`/`en`/`pl`) |
| `pattern` | Literal oder Regex |
| `priority` | Gewicht (höher = stärker) |
| `is_regex`, `is_active` | Flags |

**Fehlt heute:** Spalten für `doc_type_code` (wird aus `field_key`-Präfix abgeleitet), **`source_scope`** (subject/body/filename/attachment_text — heute alles in **einen** Blob gemischt), **`signal_kind`** (hard/soft/coherence/negative/hard_exclusion), `document_family`, `subtype_of`, `collision_group`, `required_group`. → Genau diese Lücken erzwingen die Brüche.

## 0.4 Scoring IST (wichtige Korrektur)

`match_doc_type_scored` **summiert** `priority` pro Doc-Type-Code über alle Treffer (`doc_type_buzzwords.py` L118–136) — **nicht** „höchster Einzeltreffer gewinnt". `match_doc_type_from_buzzwords` nimmt den Summen-Sieger.

**Problem:** Es ist eine **flache Summe ohne Familienlogik, ohne negative Signale, ohne Hard-Exclusion, ohne Kohärenzbindung**. Ein mehrdeutiges Wort (`rachunek`, `steuer`, `§13b`) addiert blind in einen Typ, ohne dass ein starkes Gegensignal (A1-Formularstruktur) gewinnen kann.

## 0.5 Arbitration & Validierung IST

- `arbitrate_doc_type_signals` (`classification_arbitrator.py` L153–221): **lineare** Regel-Kette (erster Treffer gewinnt): invoice_attachment-Lock → Filename-Invoice → Invoice-Signal-Winner → Bank (IBAN+Statement/Transaktionen) → Order → `None`. Wird auf manchen Pfaden **doppelt** aufgerufen.
- `validate_classification_candidate` (`classification_validate.py` L296): **nur Reject**, ersetzt nie. Weak-Terms (`bescheinigung|certificate|schein|nachweis|pass`) reichen allein nicht; `doc_type_required_*`-Pflichtsignale.
- Tax-vs-Invoice-Skip existiert **nur** in `infer_classification_from_text` (L288–290), **nicht** im Buzzword-Gewinnerpfad → die bekannte Tax/Invoice-Kollision (Peitzsch/case3).

## 0.6 Mail-Kette IST (Strukturproblem)

`resolve_message_classification` (L3134–3265): sequentielle Fall-Through-Kette
`_match_document_type_terms` → (Identity-Patch) → `arbitrate_doc_type_signals` → `_classify_message_fallback` (+ `apply_matching_rules`) → LLM (conf ≥ 0.35). `locked_entity_kind` wird erst **beim Return** angewandt. → Kette statt Aggregation = schwer nachvollziehbar, brüchig.

## 0.7 Entität IST

Identity-first: `apply_identity_first_resolution` → `resolve_identity_candidates` → UNION-Email-Lookup (`identity_email_lookup._EMAIL_UNION_SQL`, exact-email = score 1.0, P1). Rollen-Mapping `_apply_identity_pick_to_stage_item` (kontakt → Firma + entity_kind). `exact_email`-Treffer ist **nicht** durch Klassifikation überschreibbar (`apply_classification_entity_lock`).

**Defekt #1/#2 (langjährig):** `_CONTACT_INHERIT_ENTITY_KINDS = {subunternehmer, lieferant}` (L3992) — `kunde`/`mandant` fehlen, obwohl `_prematch_contact_type` `kunde → kundenkontakt` mappt → Kundenkontakt wird nie aus Master abgeleitet.

**Defekt #3 (langjährig):** `build_mail_matching_preview` setzt Mail-Ampel grün rein aus gespeichertem `mail_class_ok`, entkoppelt vom tatsächlichen Select-State.

## 0.8 `rachunek`-Realität

`rachunek` ist auf dem eingecheckten Stand **kein** `document_value_buzzword`. Es kam über Drift-Migration `0129` (wip) und existiert sonst nur im `matching_rules`-Mirror + `iban_utils`. → Lehre: Das System muss **strukturell** robust gegen mehrdeutige Wörter sein (Kohärenz + Hard-Exclusion), nicht durch Buzzword-Pflege im Einzelfall.

---

# TEIL 1 — Klassifikationsmodell (SOLL)

Klassifizierung erzeugt **nur** Scorecards, Kandidaten, Confidence, Gründe und Review-Flags. **Vor der finalen Entscheidung wird nichts in Business-Felder geschrieben.**

## 1.1 Evidence Collection (gemeinsame Signalbasis)

Alle Roh-Signale werden **getrennt mit Herkunft (source_scope)** gesammelt — nicht in einen Blob gemischt:

| Evidence | source_scope | IST-Quelle |
|---|---|---|
| Subject | `subject` | Graph mail |
| Body | `mail_body` | Graph mail |
| Sender / Empfänger / Richtung | `entity_match` | `resolve_counterparty_emails` |
| Dateiname | `filename` | Attachment |
| Attachment-Text / OCR | `attachment_text` / `ocr_text` | `text_extraction` / `ocr_fallback` |
| Beträge (Netto/USt/Brutto) | `amount_logic` | `invoice_amount_extract` |
| Datumswerte, Zeiträume | `identifier_logic` | bool-Module |
| Nummern (Rechnungs-/Bestell-/Vertrags-/Zertifikatsnr.) | `identifier_logic` | bool-Module |
| Adressen / Parteien | `attachment_text` | `invoice_party_extract` |
| DB-Entity-Matches | `entity_match` | UNION-Email |

## 1.2 Fünf Scoring-Stufen (alle erzeugen nur Kandidaten)

1. **Mail-Kommunikationstyp-Scoring** (Achse A) → Mailtyp-Kandidaten + Confidence.
2. **Entity-Scoring** (Achse C) → beteiligte Entitäten + Rollen (UNION-Email = hart).
3. **Document-Family-Scoring** (Achse B, Ebene 1) → Familie (Rechnung, Schein, Vertrag, Bestellung, Bank, Stunden, Projekt, Datei).
4. **Document-Subtype-Scoring** (Achse B, Ebene 2) → Subtyp innerhalb der Familie.
5. **Extraction Profile** (Achse D) → erst NACH finaler Typ-Entscheidung: welche Felder gespeichert werden.

## 1.3 Harte Regeln

- **Achse C (Entität via exact-email) = 100 %**, durch Klassifikation **nicht** überschreibbar (IST `apply_classification_entity_lock`).
- **User-Selektion > Entity-Lock > Score > LLM** (Präzedenz; entspricht `mailstage-matching-authority.mdc`).
- **Mailtyp ist nur Container** und darf den Dokumenttyp eines Anhangs **nicht überschreiben**. Aber starke **Kohärenz** (z. B. Rechnungsnummer in Subject **und** im Anhang) ist ein starkes Dokument-Signal (coherence_bonus).
- **Hard-Exclusion schlägt jedes weiche Signal.**

---

# TEIL 2 — Scoring-Schema

## 2.1 Signalarten (`signal_kind`)

| Signalart | Wirkung |
|---|---|
| `hard_positive` | Sehr starkes, fast eindeutiges Signal (z. B. „Rechnungsnummer: …" + Betragslogik). Großes positives Gewicht. |
| `soft_positive` | Unterstützend (z. B. Wort „Rechnung" allein). Kleines positives Gewicht. |
| `coherence_bonus` | Wenn Subject + Dateiname + Dokumentinhalt **dieselbe** Richtung/Identität (z. B. gleiche Rechnungsnr.) zeigen. Nur additiv, nie allein entscheidend. |
| `negative_signal` | Spricht gegen den Typ (z. B. Salden-/Buchungsliste gegen Rechnung). Reduziert Score. |
| `hard_exclusion` | Schließt Typ aus oder erzwingt Review (z. B. „Kontoauszug"-Struktur ⇒ keine Rechnung). Kann durch weiche Signale **nicht** überstimmt werden. |
| `required_group` | Mindestsignal-Gruppe für sichere Auto-Klassifikation (z. B. Schein braucht Zertifikatstyp **und** ein Datum). |

## 2.2 Scorecard pro Kandidat

```
score(typ) = Σ hard_positive·w_h + Σ soft_positive·w_s + Σ coherence_bonus·w_c
             − Σ negative_signal·w_n
hard_exclusion(typ) == true  ⇒  typ disqualifiziert (Score irrelevant)
required_group(typ) nicht erfüllt  ⇒  typ nicht auto-klassifizierbar (→ Kandidat/Review)
```

## 2.3 Schwellen

| Schwelle | Regel (Startwerte, kalibrierbar) |
|---|---|
| `auto_classify` | Top-Score ≥ `T_auto` **und** `required_group` erfüllt **und** keine `hard_exclusion`. |
| `needs_review` | `required_group` unerfüllt, oder Konflikt zwischen zwei Familien, oder erzwungenes Review durch `hard_exclusion`. |
| `ambiguous` | `score(top) − score(2nd) < margin` (z. B. < 50 abs. oder Faktor < 1,25 — analog IST-Tie-Break L2468–2470). |
| `hard_exclusion` | Überstimmt **niemals** durch weiche Signale; gewinnt immer. |

## 2.4 Familien- vs. Subtyp-Trennung (kritisch)

Erst **Familie** entscheiden (Rechnung vs. Schein vs. Bank …), dann **Subtyp innerhalb** der Familie. Subtypen einer Familie konkurrieren **nicht** mit Fremdfamilien. → verhindert, dass `subcontractor_invoice` mit `a1` „konkurriert"; sie liegen in verschiedenen Familien und werden über Familien-Gate getrennt.

---

# TEIL 3 — Mail-Kommunikationstypen

Jeweils: Beschreibung · typische Entitäten · hard_positive · soft_positive · negative · erwartete Anhänge · vererbbare Signale · zu speichernde Daten · Kollisionsregeln. IST-Bucket in Klammern.

### 3.1 Abwesenheitsnotiz (`abwesenheitsnotiz`)
- **Beschreibung:** Auto-Reply / Out-of-Office.
- **Entitäten:** beliebig (sender-getrieben, nicht entity-überschrieben).
- **hard_positive:** Header `Auto-Submitted`, „outofoffice", „bin abwesend bis", „on vacation until".
- **soft_positive:** „zurück am", „vertretung".
- **negative:** Rechnungs-/Bestellsignale.
- **Anhänge:** i. d. R. keine.
- **vererbbar:** keine (Container endet hier).
- **speichern:** Mail-Metadaten + Ablage.
- **Kollision:** Wenn `looks_like_invoice_mail` → **nicht** Abwesenheit (Invoice-Mail hat Vorrang).

### 3.2 Email Kunden (`emailcustomers`)
- **Beschreibung:** Mail von/an Kunden.
- **Entitäten:** kunde, kundenkontakt, mandant.
- **hard_positive:** exact-email-Match auf Kunden-Entität.
- **soft_positive:** Kundenname/Projektbezug im Subject.
- **negative:** Lieferanten-/Subunternehmer-Domain.
- **Anhänge:** Ausgangsrechnung, Bestellung, Abnahmeprotokoll, Projektdaten.
- **vererbbar:** Entitätsrolle „kunde" (für Achse C), Projektnummer (Kohärenz).
- **speichern:** Mail + Entitätsbezug.
- **Kollision:** Bucket folgt Entität (Achse C), nicht Dokument.

### 3.3 Email Bestellungen (`email_bestellungen`)
- **Beschreibung:** Bestell-Kommunikation.
- **Entitäten:** kunde/mandant (Auftraggeber), subunternehmer (Auftragnehmer).
- **hard_positive:** „Bestellung Nr.", „Purchase Order", Bestellnr.-Muster im Subject.
- **soft_positive:** „Auftrag", „Beauftragung".
- **negative:** Rechnungsnr.+Betragslogik (→ Rechnung), IBAN/Salden (→ Bank).
- **Anhänge:** `purchase_order`, `order_attachment`.
- **vererbbar:** Bestellnummer (Kohärenz mit Anhang).
- **speichern:** Mail + Bestellbezug.
- **Kollision:** Bestellung vs. Rechnung (siehe 5.4).

### 3.4 Email Organisation (`email_organisation`)
- **Beschreibung:** organisatorische/vertragliche Mails (Verträge, Bank, Behörde).
- **Entitäten:** mandant, lieferant, kunde, subunternehmer.
- **hard_positive:** Vertrags-/Behörden-/Bankkontext im Subject.
- **soft_positive:** „Unterlagen", „Vertrag", „Konto".
- **negative:** klare Rechnungs-/Stunden-Signale.
- **Anhänge:** `contract`, `bank_statement`, `tax_certificate`, `trade_registration`.
- **vererbbar:** Vertrags-/Kontonummer (Kohärenz).
- **Kollision:** breiter Bucket → Anhang entscheidet Dokumenttyp.

### 3.5 Emailnewsletter (`emailnewsletter`)
- **Beschreibung:** Massen-/Werbemail.
- **Entitäten:** keine (sender-getrieben).
- **hard_positive:** `List-Unsubscribe`-Header, Domain `newsletter.`, Sender `mailer-daemon`.
- **soft_positive:** Promo-Begriffe, hohe URL-Dichte.
- **negative:** `looks_like_invoice_mail` (blockiert Newsletter).
- **Anhänge:** meist keine.
- **vererbbar:** keine.
- **Kollision:** Invoice-Mail schlägt Newsletter.

### 3.6 Audionachricht per E-Mail (`audinachricht` / `audio_message`)
- **Beschreibung:** Sprachnachricht als Anhang (mp3/m4a/ogg).
- **Entitäten:** sender-getrieben.
- **hard_positive:** Audio-MIME/Endung im Anhang.
- **soft_positive:** „Sprachnachricht", „voice message".
- **negative:** —
- **Anhänge:** `mp3`, `audio_message`.
- **vererbbar:** Sender-Entität.
- **speichern:** Sender, Dateiname, Format, Subject, Ablage.
- **Kollision:** keine fachliche Inhaltsklassifikation ohne Transkript.

### 3.7 Email Lieferanten (`emailsuppliers`)
- **Beschreibung:** Mail von/an Lieferant.
- **Entitäten:** lieferant, lieferantenkontakt.
- **hard_positive:** exact-email-Match Lieferant.
- **soft_positive:** Lieferantenname im Subject.
- **negative:** Kunden-/Subunternehmer-Domain.
- **Anhänge:** `supplier_invoice`, Lieferschein, Vertrag.
- **vererbbar:** Rolle „lieferant" → Invoice-Subtyp `supplier_invoice` (Score-Boost, kein Override).
- **Kollision:** Rolle entscheidet Invoice-Subtyp, nicht Familie.

### 3.8 Email Stundenabrechnung (`email_stundenabrechnung`)
- **Beschreibung:** Stunden-/Leistungsnachweis-Mail.
- **Entitäten:** subunternehmer, kunde, mandant.
- **hard_positive:** „Stundenzettel", „Stundennachweis", „Tisoware", Monat/Jahr-Periodenmuster.
- **soft_positive:** „Leistungsnachweis", „Arbeitszeit".
- **negative:** Rechnungsnr.+Betragslogik (→ Rechnungsanhang mit Stunden).
- **Anhänge:** `subcontractor_timesheet`, `customer_timesheet`.
- **vererbbar:** Periode (Kohärenz).
- **Kollision:** Stundenzettel vs. Rechnungsanhang (siehe 5.6).

### 3.9 Email Subunternehmer (`emailcontractors`)
- **Beschreibung:** Mail von/an Subunternehmer.
- **Entitäten:** subunternehmer, subunternehmerkontakt.
- **hard_positive:** exact-email-Match Subunternehmer.
- **soft_positive:** SU-Name im Subject.
- **negative:** Kunden-/Lieferanten-Domain.
- **Anhänge:** `subcontractor_invoice`, A1/Scheine, `subcontractor_timesheet`.
- **vererbbar:** Rolle „subunternehmer" → Invoice-Subtyp `subcontractor_invoice` (Score-Boost, kein Override); **kein** Schein-Override durch Mailtyp.
- **Kollision:** SU-Mail mit Rechnungssignal ⇒ Rechnung; SU-Mail mit A1 ⇒ A1 (Mailtyp boostet nicht über Familien hinweg).

### 3.10 Email Rechnungen (`email_rechnungen`)
- **Beschreibung:** Rechnungs-Mail.
- **Entitäten:** subunternehmer/lieferant/kunde je nach Richtung.
- **hard_positive:** `looks_like_invoice_mail` (Rechnungswörter + Nr.-Marker), Rechnungsnr. im Subject.
- **soft_positive:** „Faktura", „Invoice".
- **negative:** Out-of-Office, Newsletter.
- **Anhänge:** Rechnungsfamilie + `invoice_attachment`.
- **vererbbar:** Rechnungsnummer (starker coherence_bonus auf Anhang), Rolle → Subtyp.
- **Kollision:** Mail-Bucket `email_rechnungen` darf Rechnungsfamilie über Schein boosten (Kohärenz), **aber** Familien-Gate bleibt: A1-Formularstruktur (hard_positive Schein) gewinnt gegen reines Mailwort.

### 3.11 E-Mail Team (`emailteam`)
- **Beschreibung:** interne Mail (eigene Firma / Mandantkontakt).
- **Entitäten:** mandant, mandantkontakt.
- **hard_positive:** Sender+Empfänger beide intern (eigene Domains/Firmen-Emails).
- **soft_positive:** interne Projektkürzel.
- **negative:** externe Gegenpartei.
- **Anhänge:** beliebig (intern).
- **vererbbar:** Rolle „mandant".
- **Kollision:** intern schlägt nicht externe Dokumentklassifikation des Anhangs.

---

# TEIL 4 — Dokumentfamilien und Dokumenttypen

Jeweils: `document_family` · `document_type` · `subtype_of` · Beschreibung · Entitäten/Rollen · hard_positive · soft_positive · negative · hard_exclusions · required_groups · Kollisionsregeln · Extraktionsfelder · Review-Bedingungen.

## A. Rechnungen (Familie `invoice`)

> Rechnung ist **eine Familie**. `subcontractor_invoice`, `supplier_invoice`, `ausgangsrechnung`, `mahnung`, `invoice_attachment` sind **Subtypen**, keine konkurrierenden Fremdfamilien.

### A.0 invoice_common (Familiensignale)
- **hard_positive:** Rechnungsnummer-Label + Wert (`Rechnungsnummer`, `Rechnung-Nr.`, `RG-Nr.`, `Faktura-Nr.`, `Invoice No.`); Betragssummenlogik Netto+USt=Brutto.
- **soft_positive:** „Rechnung", „Invoice", „Faktura", „Rechnungsdatum", „Leistungszeitraum", „Netto/Brutto/USt/MwSt", „Gesamtbetrag", „Zahlungsziel", IBAN/BIC, Aussteller+Empfänger.
- **negative:** Salden-/Buchungslisten-Dominanz (→ Bank), reine Zertifikatsstruktur (→ Schein).
- **hard_exclusion:** Kontoauszug-Struktur (Eröffnungs-/Schlusssaldo + Buchungsliste ohne Rechnungsnr.); A1-/Zertifikatsformularstruktur.
- **required_group:** {Rechnungsnummer **oder** Betragslogik} + Ausstellerbezug.

### A.1 `subcontractor_invoice` (subtype_of invoice)
- **Rolle:** Aussteller = subunternehmer; Empfänger = mandant.
- **hard_positive:** invoice_common + (Rolle subunternehmer via exact-email **oder** SU-Header).
- **Kollision:** vs. supplier_invoice nur über Rolle (Entität), nicht über Wörter.
- **Extraktion:** `invoice_nr`, `invoice_date`, `tax_id`, `currency`, `value_net_euro`, `value_vat_euro`, `value_vat_percent`, `value_gross_euro`, `tax_exchange`, `is_correction`, Parteien.

### A.2 `supplier_invoice` (subtype_of invoice)
- **Rolle:** Aussteller = lieferant.
- **hard_positive:** invoice_common + Rolle lieferant.
- **Extraktion:** wie A.1.

### A.3 `ausgangsrechnung` / Kundenrechnung (subtype_of invoice)
- **Rolle:** Aussteller = mandant (eigene Firma); Empfänger = kunde. **Parteientausch** ggü. Eingangsrechnung (kein separates Merge-Pipeline).
- **hard_positive:** invoice_common + Absender = eigene Firma.
- **Extraktion:** wie A.1 + Kunde als Empfänger.

### A.4 `invoice_attachment` / Rechnungsanhang (subtype_of invoice)
- **Beschreibung:** Anhang zur Rechnung (Positionsliste/Leistungstabelle mit Rechnungsreferenz).
- **hard_positive:** `anhang.*rechnung`/`anhang_rg`, Positions-/Zeilentabelle + Bestell-/Projektnummer + Rechnungsreferenz.
- **required_group:** Rechnungsreferenz **oder** (Bestellnr.+Positionen).
- **Extraktion:** `invoice_nr`, `bestellnummer`, `projektnummer`, `kostenart`, `value_net_euro`, `currency`, `line_items`.

### A.5 `mahnung` (subtype_of invoice)
- **hard_positive:** „Mahnung", „Zahlungserinnerung", „Verzug" + Rechnungsbezug.
- **negative:** kein Mahnkontext → normale Rechnung.

### A.6 Steuerbehandlungs-Signale (KEIN eigener Typ)
> `invoice_tax_treatment_signals`: §13b, Reverse Charge, Steuerschuldnerschaft, USt 0 %, VAT 0 %, Triangulation. Das sind **Steuerbehandlungs-Attribute innerhalb einer Rechnung** und führen **NICHT** zu `tax_certificate`. → eigener Score-Knoten `tax_exchange`, **niemals** Familienwechsel.
- `amount_logic_signals`: Netto+USt=Brutto-Konsistenz (`amounts_consistent_net_vat_gross`).
- `entity_role_logic`: incoming (Aussteller extern) vs. outgoing (Aussteller = mandant).

## B. Stunden / Abrechnungen (Familie `timesheet`)

### B.1 `customer_timesheet` (Kundenstundenzettel / Tisoware)
- **Rolle:** kunde/mandant.
- **hard_positive:** „Tisoware", „Stundenzettel", Tagestabelle mit Stunden, Periode.
- **negative:** Rechnungsnr.+Betragslogik.
- **Extraktion:** `timesheet_type`, `timesheet_period`, `lines`.

### B.2 `subcontractor_timesheet` (SU-Stundenabrechnung)
- **Rolle:** subunternehmer.
- **hard_positive:** Stundennachweis + SU-Rolle.

> **Unterscheidung Pflicht:** Stundenzettel **ohne** Rechnungsbezug = `timesheet`; Tabelle **mit** Rechnungsnummer/Betragslogik = `invoice_attachment` (Familie invoice). Kollision 5.6.

## C. Scheine / Nachweise (Familie `subscheine`)

Gemeinsame Pflicht-Extraktion **immer**: `entity/person/company`, `issue_date`, `valid_from`, `valid_until`, `certificate_number` (wenn vorhanden), `issuer`, `status` (wenn vorhanden).

| Typ | hard_positive | hard_exclusion / Abgrenzung |
|---|---|---|
| `welder_pass` (Schweißerpass) | „Schweißerpass", Normen (ISO 9606), Verfahren | gegen sonst. Zertifikat: Schweiß-Norm nötig |
| `first_aid_certificate` (Ersthelfer) | „Ersthelfer", „Erste Hilfe", Lehrgang | — |
| `forklift_license` (Staplerschein) | „Staplerschein", „Flurförderzeug" | — |
| `lift_platform_license` (Hebebühne) | „Hebebühne", „Arbeitsbühne (IPAF)" | — |
| `insurance` (Versicherungsnachweis) | „Versicherung", „Police", „Deckung" | **skip wenn A1-Formular erkannt** (IST L217–223) |
| `a1` (A1-Bescheinigung) | A1-Formularstruktur (`A1`+Bescheinigung/Formular), Entsende-Sektionen (von/bis), Sozialversicherung | „na własny rachunek" ⇒ **kein** Invoice (Kohärenz/Exclusion!) |
| `trade_registration` (Gewerbeanmeldung) | „Gewerbeanmeldung", „Gewerbeschein" | — |
| `tax_certificate` (Steuerbescheinigung / EU-USt / NIP / VAT-5UE) | **Behörden-/Bescheinigungssignal**: „Finanzamt", „Urząd Skarbowy", „VAT-5UE", „Potwierdzenie", „Unbedenklichkeitsbescheinigung", „Registrierung als VAT-EU-Steuerpflichtiger" | **hard_exclusion:** generische Wörter `Steuer/USt/VAT/NIP/§13b` reichen NICHT; wenn Rechnungsstruktur erkannt ⇒ Rechnung |
| `other_proof` (Sonstiger Nachweis) | Fallback in Familie Schein | — |

> **Kernregel C:** Generische Steuerwörter sind Steuerbehandlungssignale (Familie invoice), **nicht** Steuerbescheinigung. `tax_certificate` braucht **Behörden-/Bescheinigungssignal** (required_group).

## D. Verträge (Familie `contract`)

| Typ | subtype_of | hard_positive | Besonderheit |
|---|---|---|---|
| `contract` (Vertrag) | — | Klausel-, Parteien-, Vertragsnummernsignale | vollständiger Vertrag |
| Rahmenvertrag | contract | „Rahmenvertrag", `rahmenvertrag_su_markers` | |
| Dienstleistungsvertrag | contract | „Dienstleistungsvertrag" | |
| Subunternehmervertrag | contract | „Subunternehmervertrag" + SU-Rolle | |
| Supplier-Vertrag | contract | + Lieferant-Rolle | |
| Handyvertrag | contract | „Mobilfunk", „Handyvertrag" | |
| `contract_attachment` (Anhang Vertrag) | contract | „Anhang Vertrag" | |
| `contract_signature_page` (nur letzte Seite) | contract | Signaturblock + Parteien/Vertragsnr. (auch ohne Volltext) | `needs_reference_matching` |

- **Extraktion:** `contract_type`, `contract_number`, `contract_date`/`signature_date`, `party_1_entity`, `party_2_entity`, `party_roles`, `valid_from`, `valid_until`, `referenced_contract_uuid`, `storage_path`.
- **Review:** unterschriebene Einzelseite ⇒ `contract_signature_page`/`contract_appendix` mit `needs_reference_matching`.

## E. Bestellungen (Familie `order`)

| Typ | hard_positive |
|---|---|
| `purchase_order` (Bestellung) | „Bestellung Nr.", „Purchase Order", Bestellnr.-Muster + Positionen |
| `order_attachment` (Anhang Bestellung) | „Anhang Bestellung" |

- **negative/guards:** Invoice-Guard (`order_negative_invoice_guard`), Account-Guard (IBAN).
- **Extraktion:** `order_number`, `contract_number`, `project_number`, `amount`, `period_from`, `period_to`, `customer_entity`, `supplier_or_subcontractor_entity`, `referenced_order_uuid`, `title`.

## F. Projekt- und Kundendokumente (Familie `project`)

`abnahmeprotokoll`, `construction_plan` (Baustellenplan), `projektdaten`, `bilder`, sonstiges Dokument.
- **Verarbeitung:** oft **Ablage + Metadaten + needs_review**, keine Vollautomatik nötig.
- **Extraktion:** `project_number`, `customer_entity`, `site_address`, `period`, `document_title`, `category`, `storage_path`, `free_text_summary`, `needs_review`.

## G. Kontoauszüge (Familie `bank`)

`bank_statement`.
- **hard_positive:** IBAN + (Statement-Label **oder** ≥3 Datumswerte + Transaktions-Keywords **oder** Bankname) + Eröffnungs-/Schlusssaldo.
- **hard_exclusion (gegen Rechnung):** Bankkontext + Buchungsliste + Salden dominieren ⇒ keine Rechnung, auch bei Beträgen/IBAN.
- **Extraktion:** `bank_name`, `iban`, `mandant`/`account_owner`, `statement_number`, `period_from`, `period_to`, `opening_balance`, `closing_balance`, `currency`.

## H. Audio (Familie `media`)

`mp3`, `audio_message`.
- **hard_positive:** Audio-MIME/Endung.
- **Extraktion:** `sender_entity`, `filename`, `audio_format`, `duration` (optional), `mail_subject`, `storage_path`.
- **Regel:** keine fachliche Inhaltsklassifikation ohne Transkript.

---

# TEIL 5 — Kollisionsmatrix

Format je Konflikt: **A stark** / **B stark** / **schwach** / **→Review** / **disqualifiziert** / **Extraktionsprofil**.

| # | Konflikt | Typ A stark | Typ B stark | nur schwach | →Review | disqualifiziert (hard_exclusion) | Profil |
|---|---|---|---|---|---|---|---|
| 1 | Rechnung vs Steuerbescheinigung | Rechnungsnr.+Betragslogik | Behörden-/Bescheinigungssignal (Finanzamt, VAT-5UE, Potwierdzenie) | „Steuer/USt/§13b" allein | beide Signalgruppen vorhanden | A wenn Rechnungsstruktur ⇒ B disqualifiziert; B wenn nur generische Steuerwörter ⇒ A bleibt | invoice **vs** tax_certificate |
| 2 | Rechnung vs Rechnungsanhang | eigenständige Rechnung (Kopf+Summen) | „anhang.*rechnung" + Positionsliste + Referenz | „Position", „Menge" | Referenz fehlt | invoice_attachment-Lock greift früh | invoice **vs** invoice_attachment |
| 3 | Rechnung vs Kontoauszug | Rechnungsnr.+Aussteller | IBAN+Salden+Buchungsliste | IBAN allein, Beträge allein | Rechnungsnr. **und** Salden | Bankstruktur ⇒ Rechnung disqualifiziert | invoice **vs** bank_statement |
| 4 | Rechnung vs Bestellung | Rechnungsnr.+Betrag | Bestellnr.+Positionen, kein Invoice-Cluster | „Auftrag" | beide Nummern | Invoice-Cluster ⇒ Order-Guard disqualifiziert Order | invoice **vs** purchase_order |
| 5 | Rechnung vs Mahnung | reine Rechnung | „Mahnung/Verzug" + Rechnungsbezug | „Erinnerung" | unklar | — | invoice **vs** mahnung (beide Familie invoice) |
| 6 | Stundenzettel vs Rechnungsanhang | Stundentabelle ohne Rechnungsnr. | Stundentabelle **mit** Rechnungsnr./Betragslogik | „Stunden" | Rechnungsnr. grenzwertig | — | timesheet **vs** invoice_attachment |
| 7 | Vertrag vs Bestellung | Klauseln+Vertragsnr. | Bestellnr.+Positionen | „Vereinbarung" | beide | — | contract **vs** purchase_order |
| 8 | Vertrag vs Vertragsanhang | Volltext+Parteien | „Anhang Vertrag" | — | — | — | contract **vs** contract_attachment |
| 9 | Vollvertrag vs unterschriebene letzte Seite | vollständige Klauseln | Signaturblock+Parteien/Vertragsnr., wenig Text | nur Unterschrift | Referenz fehlt | — | contract **vs** contract_signature_page (`needs_reference_matching`) |
| 10 | Steuerbescheinigung vs Gewerbeanmeldung | Behörden-Steuerbescheinigung | „Gewerbeanmeldung/-schein" | „Amt" | beide Behördensignale | — | tax_certificate **vs** trade_registration |
| 11 | A1 vs sonstiger Nachweis | A1-Formularstruktur+Entsende-Sektionen | generischer Nachweis | „Bescheinigung" allein | A1-Token schwach | „na własny rachunek" ⇒ **nicht** Invoice | a1 **vs** other_proof |
| 12 | Schweißerpass vs sonst. Zertifikat | Schweiß-Norm (ISO 9606)+Verfahren | anderes Zertifikat | „Pass" allein | — | — | welder_pass **vs** other_proof |
| 13 | Projektunterlage vs Bestellung | Projektnr.+Baustelle, keine Bestellnr. | Bestellnr.+Positionen | „Projekt" | beide | — | project **vs** purchase_order |
| 14 | Bild/Audio vs fachliches Dokument | Audio/Bild-MIME, kein Text | Dokumenttext+Fachsignale | Dateiname allein | Mischanhang | kein Transkript ⇒ keine Inhaltsklassifikation | media **vs** Fachdokument |

> **Master-Kollisionsregel:** Familien-Gate zuerst (hard_exclusion + required_group). Subtyp-Entscheidung **innerhalb** der Familie über Rolle (Achse C) + Score. Mehrdeutige Einzelwörter (`rachunek`, `steuer`, `§13b`) sind **soft_positive** und dürfen ein familienstarkes hard_positive (A1-Struktur, Bankstruktur) **nie** kippen.

---

# TEIL 6 — Datenbank-/Regelstruktur (Schema-Vorschlag, KEINE Implementierung)

Erweitert die bestehenden Tabellen, ersetzt sie nicht. Fachliche Sonderfälle gehören perspektivisch hierhin statt hardcoded.

## 6.1 `document_types` (erweitern)
Neue Spalten: `document_family` (Familie), `subtype_of` (FK auf `document_types.code`). `allowed_entity_kinds` + `storage_data_table` bleiben (verbindliche Selektionsreferenz).

## 6.2 `classification_signals` (neu — Kern der Spec)

| Spalte | Werte |
|---|---|
| `document_type` | Ziel-Code |
| `document_family` | Familie (redundant für Familien-Gate) |
| `subtype_of` | Subtyp-Elternfamilie |
| `signal_name` | sprechender Name |
| `pattern` | Literal/Regex |
| `source_scope` | `subject` \| `mail_body` \| `filename` \| `attachment_text` \| `ocr_text` \| `entity_match` \| `amount_logic` \| `identifier_logic` |
| `signal_kind` | `hard_positive` \| `soft_positive` \| `coherence_bonus` \| `negative` \| `hard_exclusion` |
| `weight` | numerisch |
| `required_group` | Gruppen-ID für Pflicht-Mindestsignale |
| `collision_group` | Konfliktgruppe (z. B. `invoice_vs_tax`) |
| `applies_to_entity_type` | optionaler Rollenfilter |
| `extraction_fields` | Felder, die bei diesem Typ extrahiert werden |
| `review_conditions` | wann `needs_review` |
| `active` | bool |

> Bestehendes `document_value_buzzwords` ist die **Vorstufe** (nur `field_key`, `pattern`, `priority`, `is_active`). Migrationspfad: `doc_type_*`-Rows → `classification_signals` mit `signal_kind=soft_positive` als Default; hard_positive/negative/hard_exclusion/coherence neu pflegbar. **Kein** Hardcode-Löschen vor Parität (BLOCK H).

## 6.3 `matching_rules` (bestehend, erweitern)
Schon vorhanden (`conditions`/`actions` JSONB, `priority`, `source`). Heute Shadow/Dual-Run. Zielzustand: Familien-Gate + Kollisionsregeln deklarativ; `rule_engine` evaluiert `source_scope`/`signal_kind` statt flachem Blob.

---

# TEIL 7 — Ausgabeformat (Zusammenfassung)

### 7.1 Kurzmodell der Pipeline
Evidence sammeln (mit source_scope) → 5 Scorecards (Mailtyp, Entität, Familie, Subtyp, Extraktionsprofil) → Schwellen/Review → Stage-1-Liste → User-Korrektur (sofortige Reklassifizierung) → Commit. **Kein Write in Business-Felder vor finaler Entscheidung.**

### 7.2 Scoring-Grundregeln
Score = Σ(hard·w + soft·w + coherence·w) − Σ(negative·w); `hard_exclusion` disqualifiziert; `required_group` Pflicht für auto; `ambiguous` bei zu geringem Abstand; **User > Entity-Lock > Score > LLM**; Familien-Gate vor Subtyp.

### 7.3 Mail-Kommunikationstypen
11 Typen (TEIL 3), gemappt auf IST-Buckets. Mailtyp = Container, vererbt nur als Kohärenz/Score, nie als Override.

### 7.4 Dokumenttypen nach Familien
invoice (+5 Subtypen), timesheet (2), subscheine (9), contract (+Subtypen+signature_page), order (2), project (4), bank (1), media (2) — TEIL 4.

### 7.5 Kollisionsmatrix
14 Konflikte (TEIL 5) mit A/B/schwach/Review/Disqualifikation/Profil.

### 7.6 Extraktionsfelder pro Dokumenttyp
Siehe TEIL 4 je Typ; Scheine immer mit `valid_from`/`valid_until`/`issuer`/`certificate_number`; Rechnung mit Netto/USt/Brutto+Parteien; Bank mit Salden/IBAN/Periode.

### 7.7 Regel-/Pattern-Datenbankstruktur
`document_types` (+family/subtype_of) · `classification_signals` (neu, signal_kind+source_scope+collision_group+required_group) · `matching_rules` (erweitert). Migration additiv über bestehendes `document_value_buzzwords`.

### 7.8 Offene Punkte / Review-Fälle (Abstimmung nötig)
1. **Familien-Gate vs. Frozen H0:** Echte Scorecard + Familien-Gate ist strukturell die Lösung, kollidiert aber mit `mailstage-classification-engine-frozen` (Baseline-Freeze). → eigener Slice mit Shadow+Parity, kein In-place-Umbau.
2. **`source_scope` heute nicht getrennt:** Buzzwords laufen gegen **einen** gemischten Blob. Trennung nach Scope ist Voraussetzung für Kohärenz-Bonus — Migrationsaufwand.
3. **`tax_certificate`-Guard nur in `infer_classification_from_text`:** muss in den Buzzword-Gewinnerpfad/Familien-Gate gehoben werden (Kollision #1).
4. **`identity_edge_resolver` fehlt** als eigenes Modul (Regeln referenzieren es); Edge-Logik heute verstreut.
5. **`contract_signature_page` als Code existiert nicht** (nur `contract`/`contract_attachment`); Einführung = neuer Doc-Type-Slice.
6. **Audio/Transkript:** ohne Transkript keine Inhaltsklassifikation — Pipeline-Erweiterung offen.
7. **Override-Kette in `resolve_message_classification`** (Arbitration doppelt, locked_entity am Return): Ziel ist Aggregation statt Fall-Through — strukturell, separat planen.
8. **Schwellenwerte** (`T_auto`, `margin`, Gewichte) sind zu kalibrieren (golden PDFs: Kieronski, Drozdowski, Systence, Kowalski, Walczak).

---

**Nächster Schritt:** Warten auf Freigabe. Erst nach Freigabe wird daraus ein additiver, Familie-für-Familie umsetzbarer Implementierungsplan mit Shadow+Parity abgeleitet — ohne bestehende, funktionierende Matchings/Logiken zu brechen.
