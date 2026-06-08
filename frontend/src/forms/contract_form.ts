import type { DocumentFormModuleLike } from './types'

const LABELS: Record<string, string> = {
  contract_subtype: 'Vertragstyp',
  contract_number: 'Vertragsnummer',
  project_number: 'Projekt-/Bestell-Nr.',
  contract_date: 'Vertragsdatum',
  contract_until: 'Laufzeit bis',
  contract_name: 'Vertragsbezeichnung',
  signature_status: 'Signaturstatus',
  value_net_euro: 'Netto EUR',
  value_vat_percent: 'USt %',
  value_vat_euro: 'USt EUR',
  value_gross_euro: 'Brutto EUR',
  auftraggeber_company: 'Auftraggeber Firma',
  auftraggeber_street: 'Auftraggeber Strasse',
  auftraggeber_hausnr: 'Auftraggeber Hausnr.',
  auftraggeber_plz: 'Auftraggeber PLZ',
  auftraggeber_city: 'Auftraggeber Ort',
  auftraggeber_country: 'Auftraggeber Land',
  auftragnehmer_company: 'Auftragnehmer Firma',
  auftragnehmer_street: 'Auftragnehmer Strasse',
  auftragnehmer_hausnr: 'Auftragnehmer Hausnr.',
  auftragnehmer_plz: 'Auftragnehmer PLZ',
  auftragnehmer_city: 'Auftragnehmer Ort',
  auftragnehmer_country: 'Auftragnehmer Land',
  document_text_german: 'Volltext (DE)',
  document_text_original: 'Volltext (Original/PL)',
  notes: 'Notizen',
}

/** Must match backend/app/forms/contract_data.py FIELD_ORDER exactly. */
export const FIELD_ORDER = [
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
]

/** Required for finalize/commit validation in the wizard. */
export const FINALIZE_REQUIRED_FIELDS = ['contract_subtype']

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

export const contractFormModule: DocumentFormModuleLike = {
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
  fieldOrder: FIELD_ORDER,
  fieldDefs: Object.fromEntries(
    FIELD_ORDER.map((key) => [key, { key, label: LABELS[key] || key }]),
  ),
  moneyFields: new Set(['value_net_euro', 'value_vat_euro', 'value_gross_euro']),
  percentFields: new Set(['value_vat_percent']),
}

export const FORM_CODE = 'contract'
