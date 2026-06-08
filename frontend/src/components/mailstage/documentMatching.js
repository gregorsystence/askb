import { percentFromFieldStatus } from './StageMatchBars'

export const DOCUMENT_MATCH_BASE_KEYS = [
  'entity_kind',
  'prematch_entity_id',
  'prematch_contact_id',
  'document_classification',
]

export const DOCUMENT_MATCH_OPTIONAL_KEYS = ['prematch_contact_id']

const INVOICE_ATTACHMENT_CODES = new Set([
  'subcontractor_invoice',
  'supplier_invoice',
  'ausgangsrechnung',
  'eingangsrechnung_subunternehmer',
  'eingangsrechnung_lieferant',
  'invoice',
])

/** Mirror backend: include mandant recipient when invoice attachment scoring applies. */
export function resolveDocumentMatchingKeys(fieldStatus = {}) {
  const keys = [...DOCUMENT_MATCH_BASE_KEYS]
  if (fieldStatus.invoice_recipient_mandant_id != null) {
    keys.push('invoice_recipient_mandant_id')
  }
  return keys
}

export function documentMatchPercentFromFieldStatus(fieldStatus) {
  if (!fieldStatus || !Object.keys(fieldStatus).length) return null
  return percentFromFieldStatus(
    fieldStatus,
    resolveDocumentMatchingKeys(fieldStatus),
    { optionalKeys: DOCUMENT_MATCH_OPTIONAL_KEYS },
  )
}

function documentClassificationIsMatched(code, docClassificationOptions = []) {
  const normalized = String(code || '').trim()
  if (!normalized || normalized === 'other') return false
  if (INVOICE_ATTACHMENT_CODES.has(normalized)) return true
  return docClassificationOptions.some((opt) => String(opt.value) === normalized)
}

export function deriveAttachmentMatchingFieldStatus(
  preview,
  row,
  docClassificationOptions = [],
  attachment = null,
) {
  if (preview?.field_status && Object.keys(preview.field_status).length > 0) {
    return preview.field_status
  }

  const summaryStatus = row?.document_matching_summary?.field_status
  if (summaryStatus && Object.keys(summaryStatus).length > 0) {
    return summaryStatus
  }

  // Per-attachment override takes precedence over mail-item entity.
  const entityKind = String(preview?.override_entity_kind || preview?.entity_kind || row?.entity_kind || '').trim()
  const prematchEntityId = String(preview?.override_prematch_entity_id || preview?.prematch_entity_id || row?.prematch_entity_id || '').trim()
  const reasons = row?.matching_reasons || {}
  // Display-only: contact comes from the backend (real contact or empty), entity-agnostic.
  const contactId = String(
    preview?.prematch_contact_id
    || reasons.prematch_contact_id
    || reasons.mandant_contact_id
    || '',
  ).trim()

  const docClass = String(
    preview?.document_classification
    || attachment?.extracted_classification
    || row?.classification_type
    || '',
  ).trim()
  const docMatched = documentClassificationIsMatched(docClass, docClassificationOptions)

  return {
    entity_kind: entityKind && entityKind !== 'unknown' ? 'match' : 'no_match',
    prematch_entity_id: prematchEntityId ? 'match' : 'no_match',
    prematch_contact_id: contactId ? 'match' : 'pending',
    document_classification: docClass ? (docMatched ? 'match' : 'no_match') : 'pending',
  }
}

export function resolveRowDocumentMatchPercent(row) {
  const summary = row?.document_matching_summary
  if (summary && summary.attachment_count != null) {
    const fromSummary = Number(summary.percent)
    if (Number.isFinite(fromSummary)) return fromSummary
  }

  const fromFieldStatus = documentMatchPercentFromFieldStatus(summary?.field_status)
  if (fromFieldStatus != null) return fromFieldStatus

  const hasAttachments = Boolean(
    row?.has_attachments || Number(row?.attachment_count || 0) > 0,
  )
  if (!hasAttachments) return 100

  if (String(row?.matching_status || '') === 'matched') {
    const entityKind = String(row?.entity_kind || '').trim()
    const prematchEntityId = String(row?.prematch_entity_id || '').trim()
    const docClass = String(row?.classification_type || '').trim()
    if (
      entityKind
      && entityKind !== 'unknown'
      && prematchEntityId
      && docClass
      && docClass !== 'other'
    ) {
      return documentMatchPercentFromFieldStatus({
        entity_kind: 'match',
        prematch_entity_id: 'match',
        prematch_contact_id: 'match',
        document_classification: 'match',
      }) ?? 0
    }
  }

  return 0
}

export function mergeDocumentMatchingSummary(liveSummary, dbSummary) {
  if (!liveSummary) return dbSummary ?? null
  if (!dbSummary) return liveSummary
  const livePct = Number(liveSummary.percent ?? 0)
  const dbPct = Number(dbSummary.percent ?? 0)
  const liveHasCount = liveSummary.attachment_count != null
  const dbHasCount = dbSummary.attachment_count != null
  if (liveHasCount && !dbHasCount) return liveSummary
  if (dbHasCount && !liveHasCount) return dbSummary
  return livePct >= dbPct ? liveSummary : dbSummary
}
