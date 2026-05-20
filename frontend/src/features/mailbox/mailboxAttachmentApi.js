import { documentsApi, emailStageApi } from '../../lib/api'

const TIMESHEET_CODES = new Set(['customer_timesheet', 'subcontractor_timesheet'])
const ATTACHMENT_CLASSIFICATION_STORAGES = new Set(['documents', 'documents_timesheets', 'documents_invoices'])

export function filterMailTypeDocumentTypes(documentTypes = []) {
  return documentTypes.filter(
    (row) => String(row.storage_data_table || row.storage_target_table || '').toLowerCase() === 'documents_email',
  )
}

export function filterAttachmentClassificationDocumentTypes(documentTypes = []) {
  return documentTypes.filter((row) => {
    const storage = String(row.storage_data_table || row.storage_target_table || 'documents').toLowerCase()
    if (ATTACHMENT_CLASSIFICATION_STORAGES.has(storage)) return true
    return storage === 'documents' && TIMESHEET_CODES.has(String(row.code || ''))
  })
}

export async function loadMailboxAttachmentBlob({ attachment, emailId }) {
  const viewerKind = attachment?.viewer_kind || 'email_attachment'
  const storageRefId = attachment?.storage_ref_id
  const documentId = attachment?.document_id

  if (viewerKind === 'invoice' && storageRefId) {
    const { blob } = await documentsApi.invoiceFileBlob(storageRefId)
    return blob
  }

  if (viewerKind === 'document' && documentId) {
    const { blob } = await documentsApi.fileBlob(documentId)
    return blob
  }

  return emailStageApi.mailboxAttachmentFileBlob(emailId, attachment.id)
}
