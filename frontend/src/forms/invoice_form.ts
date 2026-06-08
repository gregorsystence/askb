import type { DocumentFormModuleLike } from './types'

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

/** Must match backend/app/forms/invoice_data.py FIELD_ORDER exactly. */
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

/** Required for finalize/commit validation in EmailImportWizard (was STRICT_FINALIZE_FIELDS). */
export const FINALIZE_REQUIRED_FIELDS = [
  'sender_company',
  'sender_street',
  'sender_hausnr',
  'sender_plz',
  'sender_city',
  'sender_country',
  'sender_email',
  'recipient_company',
  'recipient_street',
  'recipient_hausnr',
  'recipient_plz',
  'recipient_city',
  'recipient_country',
  'invoice_nr',
  'invoice_date',
  'tax_id',
  'value_net_euro',
  'value_vat_euro',
  'value_vat_percent',
  'value_gross_euro',
  'tax_exchange',
]

const SENDER_TYPE_OPTIONS = [
  { value: 'subunternehmer', label: 'Subunternehmer' },
  { value: 'lieferant', label: 'Lieferant' },
  { value: 'mandant', label: 'Mandant' },
  { value: 'kunde', label: 'Kunde' },
]

type EntityOption = { id: string; label: string }

/** Select options for Bezugsdaten fields (B3-11). */
export function buildInvoiceBezugFieldMeta(
  values: Record<string, unknown>,
  entityOptionsByKind: Record<string, EntityOption[]>,
  baseMeta: Record<string, unknown> = {},
) {
  const senderType = String(values.sender_type || '').trim()
  const refOptions = (entityOptionsByKind[senderType] || []).map((opt) => ({
    value: String(opt.id),
    label: opt.label,
  }))
  return {
    ...baseMeta,
    sender_type: {
      ...(baseMeta.sender_type as object || {}),
      options: SENDER_TYPE_OPTIONS,
    },
    sender_reference_id: {
      ...(baseMeta.sender_reference_id as object || {}),
      options: refOptions,
    },
  }
}

type EditableField = { key: string; label: string; readOnly?: boolean }

/** Replaces DocumentsInvoicesPage buildEditableFields (S1-13). */
export function buildInvoiceEditableFields(
  row: Record<string, unknown> | null | undefined,
): EditableField[] {
  const cur = String(row?.currency || 'EUR')
  const mandantLocked = Boolean(row?.mandant_id)
  const labelMap = Object.fromEntries(
    FIELD_ORDER.map((key) => [key, invoiceIncomingFormModule.labelForField?.(key, { currency: cur }) || key]),
  )
  const extra: EditableField[] = [
    { key: 'document_stored_name', label: 'Speicherdateiname', readOnly: true },
    { key: 'document_file_name', label: 'Upload-Dateiname', readOnly: true },
    { key: 'mandant_name', label: 'Mandant', readOnly: true },
    { key: 'currency', label: 'Währung', readOnly: true },
  ]
  const readOnlyKeys = new Set([
    'invoice_type',
    'sender_type',
    'sender_reference_id',
    'paid_status',
    'classification_status',
    ...(mandantLocked
      ? ['recipient_company', 'recipient_firstname', 'recipient_name', 'recipient_street', 'recipient_hausnr', 'recipient_plz', 'recipient_city', 'recipient_country']
      : []),
  ])
  return [
    ...FIELD_ORDER.map((key) => ({
      key,
      label: labelMap[key] || key,
      readOnly: readOnlyKeys.has(key) || key === 'invoice_type',
    })),
    ...extra,
  ]
}

export const invoiceIncomingFormModule: DocumentFormModuleLike = {
  docTypeCodes: ['supplier_invoice', 'subcontractor_invoice', 'invoice', 'rechnung', 'faktura'],
  fieldOrder: FIELD_ORDER,
  fieldDefs: Object.fromEntries(
    FIELD_ORDER.map((key) => [
      key,
      {
        key,
        label: LABELS[key] || key,
        ...(key === 'classification_status'
          ? {
              options: [
                { value: 'not_finalized', label: 'not_finalized' },
                { value: 'finalized', label: 'finalized' },
              ],
            }
          : {}),
      },
    ]),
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

export const FORM_CODE = 'invoice_incoming'
