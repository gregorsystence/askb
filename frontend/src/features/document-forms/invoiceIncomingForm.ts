import type { DocumentFormModule } from './types'

const LABELS: Record<string, string> = {
  sender_type: 'Absender-Typ',
  sender_reference_id: 'Absender-Referenz',
  invoice_type: 'Rechnungstyp',
  paid_status: 'Zahlstatus',
  classification_status: 'Klassifizierungsstatus',
  invoice_nr: 'Rechnungsnummer',
  invoice_date: 'Rechnungsdatum',
  tax_id: 'Steuernummer',
  value_net_euro: 'Netto EUR',
  value_vat_euro: 'USt EUR',
  value_vat_percent: 'USt %',
  value_gross_euro: 'Brutto EUR',
  tax_exchange: 'Steuerschuldnerschaft',
  sender_name: 'Absender Nachname',
  sender_firstname: 'Absender Vorname',
  sender_company: 'Absender Firma',
  sender_street: 'Absender Strasse',
  sender_hausnr: 'Absender Hausnr.',
  sender_plz: 'Absender PLZ',
  sender_city: 'Absender Ort',
  sender_country: 'Absender Land',
  sender_email: 'Absender E-Mail',
  recipient_name: 'Empfänger Nachname',
  recipient_firstname: 'Empfänger Vorname',
  recipient_company: 'Empfänger Firma',
  recipient_street: 'Empfänger Strasse',
  recipient_hausnr: 'Empfänger Hausnr.',
  recipient_plz: 'Empfänger PLZ',
  recipient_city: 'Empfänger Ort',
  recipient_country: 'Empfänger Land',
}

export const FIELD_ORDER = [
  'invoice_nr',
  'invoice_date',
  'tax_id',
  'value_net_euro',
  'value_gross_euro',
  'value_vat_percent',
  'value_vat_euro',
  'tax_exchange',
  'sender_name',
  'sender_firstname',
  'sender_company',
  'sender_street',
  'sender_hausnr',
  'sender_plz',
  'sender_city',
  'sender_country',
  'sender_email',
  'recipient_name',
  'recipient_firstname',
  'recipient_company',
  'recipient_street',
  'recipient_hausnr',
  'recipient_plz',
  'recipient_city',
  'recipient_country',
  'sender_type',
  'sender_reference_id',
  'invoice_type',
  'paid_status',
  'classification_status',
]

export const invoiceIncomingFormModule: DocumentFormModule = {
  docTypeCodes: ['supplier_invoice', 'subcontractor_invoice', 'invoice', 'rechnung', 'faktura'],
  fieldOrder: FIELD_ORDER,
  fieldDefs: Object.fromEntries(
    FIELD_ORDER.map((key) => [key, { key, label: LABELS[key] || key }]),
  ),
  moneyFields: new Set(['value_net_euro', 'value_vat_euro', 'value_gross_euro']),
  percentFields: new Set(['value_vat_percent']),
  booleanFields: new Set(['tax_exchange']),
  labelForField: (key, ctx) => {
    const code = String(ctx?.currency || 'EUR').toUpperCase()
    if (key === 'value_net_euro') return code === 'PLN' ? 'Netto PLN' : 'Netto EUR'
    if (key === 'value_vat_euro') return code === 'PLN' ? 'USt PLN' : 'USt EUR'
    if (key === 'value_gross_euro') return code === 'PLN' ? 'Brutto PLN' : 'Brutto EUR'
    return LABELS[key] || key
  },
}
