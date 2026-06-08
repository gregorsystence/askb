import type { DocumentFormModuleLike } from './types'

const LABELS: Record<string, string> = {
  order_number: 'Bestellnummer',
  project_number: 'Projektnummer',
  contract_number: 'Vertragsnummer',
  order_date: 'Bestelldatum',
  direction: 'Richtung',
  service_period_start: 'Leistungszeitraum von',
  service_period_end: 'Leistungszeitraum bis',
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
  notes: 'Notizen',
  lines: 'Positionen',
}

/** Must match backend/app/forms/order_data.py FIELD_ORDER exactly. */
export const FIELD_ORDER = [
  'order_number',
  'project_number',
  'contract_number',
  'order_date',
  'direction',
  'service_period_start',
  'service_period_end',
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
  'notes',
  'lines',
]

/** Required for finalize/commit validation in the wizard. */
export const FINALIZE_REQUIRED_FIELDS = [
  'order_number',
  'auftraggeber_company',
  'auftragnehmer_company',
]

export const invoiceLikeOrderFormModule: DocumentFormModuleLike = {
  docTypeCodes: ['purchase_order', 'order_attachment'],
  fieldOrder: FIELD_ORDER,
  fieldDefs: Object.fromEntries(
    FIELD_ORDER.map((key) => [key, { key, label: LABELS[key] || key }]),
  ),
  moneyFields: new Set(['value_net_euro', 'value_vat_euro', 'value_gross_euro']),
  percentFields: new Set(['value_vat_percent']),
}

export const orderFormModule = invoiceLikeOrderFormModule
export const FORM_CODE = 'order_incoming'
