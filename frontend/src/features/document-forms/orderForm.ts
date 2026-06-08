import type { DocumentFormModule, FieldDef } from './types'

// Bestellung form: invoice-derived but standalone. Project/order/contract numbers,
// amounts, Auftraggeber/Auftragnehmer party blocks, direction, and a dynamic
// position list. Field keys mirror backend forms/order_data.py (form parity).
export const ORDER_DIRECTION_LABELS: Record<string, string> = {
  received: 'Eingang (Kunde → ASKB)',
  sent: 'Ausgang (ASKB → Subunternehmer)',
}

const BASE_FIELD_DEFS: Record<string, FieldDef> = {
  order_number: { key: 'order_number', label: 'Bestellnummer', type: 'text' },
  project_number: { key: 'project_number', label: 'Projektnummer', type: 'text' },
  contract_number: { key: 'contract_number', label: 'Vertragsnummer', type: 'text' },
  order_date: { key: 'order_date', label: 'Bestelldatum', type: 'date' },
  direction: {
    key: 'direction',
    label: 'Richtung',
    type: 'select',
    options: [
      { value: 'received', label: ORDER_DIRECTION_LABELS.received },
      { value: 'sent', label: ORDER_DIRECTION_LABELS.sent },
    ],
  },
  service_period_start: { key: 'service_period_start', label: 'Leistungszeitraum von', type: 'date' },
  service_period_end: { key: 'service_period_end', label: 'Leistungszeitraum bis', type: 'date' },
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
  notes: { key: 'notes', label: 'Notizen', type: 'text' },
  lines: { key: 'lines', label: 'Positionen', type: 'lines' },
}

export const orderFormModule: DocumentFormModule = {
  docTypeCodes: ['purchase_order', 'order_attachment'],
  fieldOrder: [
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
  ],
  fieldDefs: BASE_FIELD_DEFS,
  moneyFields: new Set(['value_net_euro', 'value_vat_euro', 'value_gross_euro']),
  percentFields: new Set(['value_vat_percent']),
  linesVariant: 'order',
}

export default orderFormModule
