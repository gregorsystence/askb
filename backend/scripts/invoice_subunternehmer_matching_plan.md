# Subunternehmer-Rechnungsmatching — Diagnose & Fix

## Problem (Live-DB bestätigt)

**Beispiel FV 25/12/02 (Sultanowski):**
- Mail-Kontakt: `Biuro Rachunkowe Emilia Kurp` (`subunternehmerkontakt`, nur Buchhaltung)
- Rechnungstext SPRZEDAWCA: `Firma Usługowa "SUŁTAN" KRZYSZTOF SUŁTANOWSKI`
- NABYWCA: `IASP SPÓŁKA Z OGRANICZONĄ ODPOWIEDZIALNOŚCIĄ`
- **Falsch gespeichert:** Absender-Name = Buchhaltungskontakt; Empfänger = `Askb Anlagenservice` / Kai Bischoff (Default ohne Textnachweis)
- **mandant_id** war korrekt (IASP), aber `recipient_company` widersprach dem Text

**Ausmaß (Repair-Script Dry-Run):** 109 SU-Rechnungen gescannt → 26 Absender, 101 Empfänger betroffen.

## Root Cause

| Bug | Ort |
|-----|-----|
| `subunternehmerkontakt` ohne Contractor-Stamm-Prefill | `invoice_bool._entity_kind_prefill_from_uuid` |
| Commit: Mail-From-Name statt Subunternehmer-Stamm | `email_stage._build_takeover_suggestion` |
| Historische DB-Prefills überschreiben Empfänger | `_load_invoice_db_prefill` (recipient_* entfernt) |
| Mandant-Kontakt (Kai Bischoff) ohne Text-Gegenprüfung | `resolve_mandant_recipient_contact_prefill` |
| ASKB-Default statt OCR-NABYWCA | Commit-Pfad ignorierte Mandant+Text-Kombination |

## Regeln (Soll)

1. **Matching** darf über `subunternehmerkontakt` laufen.
2. **Rechnungsdaten Absender** immer vom **Subunternehmer-Stamm** (`contractors`), nie vom Kontakt.
3. **Empfänger/Mandant:** Zuerst Mandant per **Rechnungstext** validieren (Firma, Adresse, PLZ, ggf. Kontaktname im Text) — **nie** über Empfänger-E-Mail oder ASKB-Default.
4. Nach erfolgreicher Validierung: **Empfängerfelder aus Mandant-DB-Stamm** (`mandants`).
5. Mandant-Kontaktperson nur wenn Name **im Rechnungstext** vorkommt.
6. `sender_reference_id` = **Contractor-UUID**, nie Contact-UUID.

## Umsetzung

### Code
- `invoice_bool.resolve_subcontractor_contractor_id`
- `subunternehmerkontakt` → Contractor-Prefill in `load_entity_master_prefill`
- `_build_takeover_suggestion` / `_sync_invoice_documents_from_stage_item` angepasst
- `resolve_mandant_recipient_contact_prefill(invoice_text=...)`

### DB-Korrektur
```bash
python scripts/repair_invoice_subunternehmer_sender.py        # Dry-Run
python scripts/repair_invoice_subunternehmer_sender.py --apply
```

### UI (Rechnungsliste)
- Spalte **Empfänger/Mandant**
- Feld **Mandant** im Detailpanel
- Button **Reklass.** in jeder Zeile + Popup `ReclassifyDialog`

## Verifikation

Nach `--apply` für FV 25/12/02:
- `sender_name` = Sultanowski (Contractor)
- `recipient_company` = IASP … (aus OCR)
- `recipient_name` = NULL (Bischoff nicht im Text)
