import { GenericDocumentForm } from './forms/GenericDocumentForm'
import { InvoiceForm } from './forms/InvoiceForm'
import { ScheinForm } from './forms/ScheinForm'

const INVOICE_CODES = new Set([
  'supplier_invoice',
  'subcontractor_invoice',
  'invoice',
  'rechnung',
  'faktura',
])

const SCHEIN_CODES = new Set([
  'a1_certificate',
  'stapler_certificate',
  'lift_certificate',
  'welder_certificate',
  'insurance_certificate',
  'tax_certificate',
  'subschein',
  'certificate',
  'pass',
  'nachweis',
  'first_aid_certificate',
])

export function resolveReclassifyFormComponent(documentTypeCode) {
  const code = String(documentTypeCode || '').trim()
  if (INVOICE_CODES.has(code)) return InvoiceForm
  if (SCHEIN_CODES.has(code)) return ScheinForm
  return GenericDocumentForm
}
