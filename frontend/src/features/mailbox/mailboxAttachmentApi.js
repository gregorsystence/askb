import { emailStageApi } from '../../lib/api'

const TIMESHEET_CODES = new Set(['customer_timesheet', 'subcontractor_timesheet'])
const ATTACHMENT_CLASSIFICATION_STORAGES = new Set([
  'documents',
  'documents_customer',
  'documents_timesheets',
  'documents_invoices',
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
  const { blob } = await emailStageApi.mailboxAttachmentFileBlob(emailId, attachment.id)
  return blob
}
