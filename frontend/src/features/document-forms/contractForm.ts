import type { DocumentFormModule, FieldDef } from './types'

// Contract form: SU-Scheine principle (one form, many subtypes discriminated by
// contract_subtype). Invoice-derived value fields + Auftraggeber/Auftragnehmer party
// blocks + signature status + read-only full-text preview. NO position lines.
// Field keys mirror backend forms/contract_data.py (form parity).
export const CONTRACT_SUBTYPE_LABELS: Record<string, string> = {
  contract: 'Vertrag (generisch)',
  werkvertrag: 'Werkvertrag',
  rahmenvertrag: 'Rahmenvertrag',
  nda: 'Geheimhaltung (NDA)',
  contract_amendment: 'Nachtrag / Ergänzung',
  equipmentliste: 'Equipmentliste',
  ehs_terms: 'EHS-Bestimmungen',
  agb_subcontractor: 'AGB Nachunternehmer',
  workpackage: 'Workpackage',
}

export const CONTRACT_SIGNATURE_LABELS: Record<string, string> = {
  signed: 'Signiert',
  unsigned: 'Nicht signiert',
  unknown: 'Unbekannt',
}

const SUBTYPE_OPTIONS = Object.entries(CONTRACT_SUBTYPE_LABELS).map(([value, label]) => ({ value, label }))
const SIGNATURE_OPTIONS = Object.entries(CONTRACT_SIGNATURE_LABELS).map(([value, label]) => ({ value, label }))

const BASE_FIELD_DEFS: Record<string, FieldDef> = {
  contract_subtype: { key: 'contract_subtype', label: 'Vertragstyp', type: 'select', options: SUBTYPE_OPTIONS },
  contract_number: { key: 'contract_number', label: 'Vertragsnummer', type: 'text' },
  project_number: { key: 'project_number', label: 'Projekt-/Bestell-Nr.', type: 'text' },
  contract_date: { key: 'contract_date', label: 'Vertragsdatum', type: 'date' },
  contract_until: { key: 'contract_until', label: 'Laufzeit bis', type: 'date' },
  contract_name: { key: 'contract_name', label: 'Vertragsbezeichnung', type: 'text' },
  signature_status: { key: 'signature_status', label: 'Signaturstatus', type: 'select', options: SIGNATURE_OPTIONS },
  value_net_euro: { key: 'value_net_euro', label: 'Netto EUR', type: 'money' },
  value_vat_percent: { key: 'value_vat_percent', label: 'USt %', type: 'percent' },
  value_vat_euro: { key: 'value_vat_euro', label: 'USt EUR', type: 'money' },
  value_gross_euro: { key: 'value_gross_euro', label: 'Brutto EUR', type: 'money' },
  auftraggeber_company: { key: 'auftraggeber_company', label: 'Auftraggeber Firma', type: 'text' },
  auftraggeber_street: { key: 'auftraggeber_street', label: 'Auftraggeber Strasse', type: 'text' },
  auftraggeber_hausnr: { key: 'auftraggeber_hausnr', label: 'Auftraggeber Hausnr.', type: 'text' },
  auftraggeber_plz: { key: 'auftraggeber_plz', label: 'Auftraggeber PLZ', type: 'text' },
  auftraggeber_city: { key: 'auftraggeber_city', label: 'Auftraggeber Ort', type: 'text' },
  auftraggeber_country: { key: 'auftraggeber_country', label: 'Auftraggeber Land', type: 'text' },
  auftragnehmer_company: { key: 'auftragnehmer_company', label: 'Auftragnehmer Firma', type: 'text' },
  auftragnehmer_street: { key: 'auftragnehmer_street', label: 'Auftragnehmer Strasse', type: 'text' },
  auftragnehmer_hausnr: { key: 'auftragnehmer_hausnr', label: 'Auftragnehmer Hausnr.', type: 'text' },
  auftragnehmer_plz: { key: 'auftragnehmer_plz', label: 'Auftragnehmer PLZ', type: 'text' },
  auftragnehmer_city: { key: 'auftragnehmer_city', label: 'Auftragnehmer Ort', type: 'text' },
  auftragnehmer_country: { key: 'auftragnehmer_country', label: 'Auftragnehmer Land', type: 'text' },
  document_text_german: { key: 'document_text_german', label: 'Volltext (DE)', type: 'readonly' },
  document_text_original: { key: 'document_text_original', label: 'Volltext (Original/PL)', type: 'readonly' },
  notes: { key: 'notes', label: 'Notizen', type: 'text' },
}

export const contractFormModule: DocumentFormModule = {
  docTypeCodes: [
    'contract',
    'werkvertrag',
    'rahmenvertrag',
    'nda',
    'contract_amendment',
    'equipmentliste',
    'ehs_terms',
    'agb_subcontractor',
    'workpackage',
  ],
  fieldOrder: [
    'contract_subtype',
    'contract_number',
    'project_number',
    'contract_date',
    'contract_until',
    'contract_name',
    'signature_status',
    'value_net_euro',
    'value_vat_percent',
    'value_vat_euro',
    'value_gross_euro',
    'auftraggeber_company',
    'auftraggeber_street',
    'auftraggeber_hausnr',
    'auftraggeber_plz',
    'auftraggeber_city',
    'auftraggeber_country',
    'auftragnehmer_company',
    'auftragnehmer_street',
    'auftragnehmer_hausnr',
    'auftragnehmer_plz',
    'auftragnehmer_city',
    'auftragnehmer_country',
    'document_text_german',
    'document_text_original',
    'notes',
  ],
  fieldDefs: BASE_FIELD_DEFS,
  moneyFields: new Set(['value_net_euro', 'value_vat_euro', 'value_gross_euro']),
  percentFields: new Set(['value_vat_percent']),
  readonlyFields: new Set(['document_text_german', 'document_text_original']),
}

export default contractFormModule
