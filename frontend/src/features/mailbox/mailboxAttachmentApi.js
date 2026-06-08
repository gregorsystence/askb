import { emailStageApi } from '../../lib/api'

const TIMESHEET_CODES = new Set([
  'customer_timesheet',
  'subcontractor_timesheet',
  'internal_timesheet',
  'stundenzettel',
])
const ATTACHMENT_CLASSIFICATION_STORAGES = new Set([
  'documents',
  'documents_customer',
  'documents_timesheets',
  'documents_invoices',
  'documents_orders',
  'documents_contracts',
  'documents_suscheine',
  'documents_other',
])

export function classificationAllowedForEntity(documentTypes, code, entityKind) {
  const dt = (documentTypes || []).find((d) => String(d.code) === String(code))
  const allowed = dt?.allowed_entity_kinds
  if (!allowed?.length) return true
  const kind = String(entityKind || '').trim()
  if (!kind || kind === 'unknown') return false
  return allowed.includes(kind)
}

export function filterMailTypeDocumentTypes(documentTypes = []) {
  return documentTypes.filter(
    (row) => String(row.storage_data_table || row.storage_target_table || '').toLowerCase() === 'documents_email',
  )
}

const FIRM_ENTITY_KIND_MAP = {
  kundenkontakt: 'kunde',
  lieferantenkontakt: 'lieferant',
  subunternehmerkontakt: 'subunternehmer',
  mandantkontakt: 'mandant',
}

function firmEntityKind(entityKind) {
  const kind = String(entityKind || '').trim()
  return FIRM_ENTITY_KIND_MAP[kind] || kind
}

/** Mail-level classification: storage documents_email + optional entity filter. Labels only in UI. */
export function filterMailClassificationDocumentTypes(documentTypes = [], entityKind = null) {
  const kind = String(entityKind || '').trim()
  const firmKind = firmEntityKind(kind)
  return documentTypes.filter((row) => {
    const storage = String(row.storage_data_table || row.storage_target_table || '').toLowerCase()
    if (storage !== 'documents_email') return false
    if (!kind || kind === 'unknown') return true
    const allowed = row.allowed_entity_kinds
    if (!Array.isArray(allowed) || allowed.length === 0) return true
    return allowed.includes(kind) || (firmKind !== kind && allowed.includes(firmKind))
  })
}

const MAIL_CLASSIFICATION_BUCKET = {
  subcontractor_invoice: 'email_rechnungen',
  supplier_invoice: 'email_rechnungen',
  subcontractor_timesheet: 'email_stundenabrechnung',
  customer_timesheet: 'email_stundenabrechnung',
  purchase_order: 'email_bestellungen',
  contract: 'email_organisation',
  bank_statement: 'email_organisation',
  other_proof: 'email_organisation',
  other: 'email_organisation',
}

const DEFAULT_MAIL_CLASSIFICATION_FALLBACK = 'email_organisation'

const MAIL_CLASSIFICATION_FALLBACK_LABELS = {
  abwesenheitsnotiz: 'Abwesenheitsnotiz',
  emailteam: 'E-Mail Team',
  email_bestellungen: 'Email Bestellungen',
  emailcustomers: 'Email Kunden',
  emailsuppliers: 'Email Lieferanten',
  email_organisation: 'Email Organisation',
  email_rechnungen: 'Email Rechnungen',
  email_stundenabrechnung: 'Email Stundenabrechnung',
  emailcontractors: 'Email Subunternehmer',
  emailnewsletter: 'Emailnewsletter',
}

/** Map attachment/doc classification to documents_email bucket (mirrors backend coerce). */
export function coerceMailClassificationCode(documentTypes = [], code) {
  const normalized = String(code || '').trim()
  if (!normalized) return ''
  const row = (documentTypes || []).find((dt) => String(dt.code || '').trim() === normalized)
  const storage = String(row?.storage_data_table || row?.storage_target_table || '').toLowerCase()
  if (storage === 'documents_email') return normalized
  return MAIL_CLASSIFICATION_BUCKET[normalized] || DEFAULT_MAIL_CLASSIFICATION_FALLBACK
}

/** Resolve mail-level classification code for selects and ampel (preview → reasons → coerce). */
export function resolveMailClassificationCodeForRow(row, documentTypes = []) {
  const fromPreview = String(row?.mail_matching_preview?.mail_classification || '').trim()
  if (fromPreview) return fromPreview
  const fromReasons = String(row?.matching_reasons?.mail_classification || '').trim()
  if (fromReasons) return fromReasons
  return coerceMailClassificationCode(documentTypes, row?.classification_type)
}

/** Resolve label_de for a mail classification code — never fall back to raw code in UI. */
export function mailClassificationLabel(documentTypes = [], code, fallbackLabelDe = null) {
  const normalized = String(code || '').trim()
  if (!normalized) return '—'
  const row = (documentTypes || []).find((dt) => String(dt.code || '').trim() === normalized)
  const label = String(
    row?.label_de || fallbackLabelDe || MAIL_CLASSIFICATION_FALLBACK_LABELS[normalized] || '',
  ).trim()
  return label || '—'
}

export function buildMailClassificationSelectOptions(
  documentTypes = [],
  entityKind = null,
  selectedCode = null,
  selectedLabelFallback = null,
) {
  const filtered = filterMailClassificationDocumentTypes(documentTypes, entityKind)
  const byValue = new Map()
  for (const row of filtered) {
    const value = String(row.code || '').trim()
    if (!value || byValue.has(value)) continue
    byValue.set(value, {
      value,
      label: mailClassificationLabel(documentTypes, value),
    })
  }
  let effectiveSelected = String(selectedCode || '').trim()
  if (effectiveSelected && !byValue.has(effectiveSelected)) {
    const coerced = coerceMailClassificationCode(documentTypes, effectiveSelected)
    if (coerced) effectiveSelected = coerced
  }
  if (effectiveSelected && !byValue.has(effectiveSelected)) {
    const label = mailClassificationLabel(documentTypes, effectiveSelected, selectedLabelFallback)
    if (label !== '—') {
      byValue.set(effectiveSelected, { value: effectiveSelected, label })
    }
  }
  return [...byValue.values()]
    .filter((opt) => opt.value && opt.label && opt.label !== '—')
    .sort((a, b) => a.label.localeCompare(b.label, 'de'))
}

export function filterAttachmentClassificationDocumentTypes(documentTypes = [], entityKind = null) {
  return documentTypes.filter((row) => {
    const storage = String(row.storage_data_table || row.storage_target_table || 'documents').toLowerCase()
    if (!ATTACHMENT_CLASSIFICATION_STORAGES.has(storage)) return false
    if (storage === 'documents' && TIMESHEET_CODES.has(String(row.code || ''))) return true
    return classificationAllowedForEntity(documentTypes, row.code, entityKind)
  })
}

export async function loadMailboxAttachmentBlob({ attachment, emailId }) {
  if (!attachment?.id || !emailId) {
    throw new Error('attachment_or_email_missing')
  }
  const { blob, contentType } = await emailStageApi.mailboxAttachmentFileBlob(emailId, attachment.id)
  return { blob, contentType }
}
