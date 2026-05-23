import type { DocumentFormModule } from './types'

const LABELS: Record<string, string> = {
  invoice_nr: 'Rechnungsnummer',
  bestellnummer: 'Bestellnummer',
  projektnummer: 'Projektnummer',
  kostenart: 'Kostenart',
  value_net_euro: 'Netto EUR',
  currency: 'Währung',
  line_items: 'Positionen (JSON)',
  notes: 'Notizen',
}

const FIELD_ORDER = [
  'invoice_nr',
  'bestellnummer',
  'projektnummer',
  'kostenart',
  'value_net_euro',
  'currency',
  'line_items',
  'notes',
]

export const invoiceAttachmentFormModule: DocumentFormModule = {
  docTypeCodes: ['invoice_attachment'],
  fieldOrder: FIELD_ORDER,
  fieldDefs: Object.fromEntries(
    FIELD_ORDER.map((key) => [
      key,
      { key, label: LABELS[key], type: key === 'line_items' ? 'json' : key === 'value_net_euro' ? 'money' : 'text' },
    ]),
  ),
  moneyFields: new Set(['value_net_euro']),
}
