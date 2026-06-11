import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { authApi, contactsApi, contractorContactsApi, contractorsApi, customerContactsApi, customersApi, documentsApi, emailStageApi, finanzenApi, mandantContactsApi, mandantsApi, supplierContactsApi, suppliersApi } from '../lib/api'
import {
  buildMailClassificationSelectOptions,
  filterAttachmentClassificationDocumentTypes,
  mailClassificationLabel,
  resolveMailClassificationCodeForRow,
} from '../features/mailbox/mailboxAttachmentApi'
import { StageMatchBars, percentFromFieldStatus } from '../components/mailstage/StageMatchBars'
import { StageMatchingColumn, MAIL_MATCH_KEYS, deriveMailMatchingFieldStatus } from '../components/mailstage/StageMatchingColumn'
import {
  StageAttachmentMatchingColumn,
  deriveAttachmentMatchingFieldStatus,
} from '../components/mailstage/StageAttachmentMatchingColumn'
import {
  documentMatchPercentFromFieldStatus,
  mergeDocumentMatchingSummary,
  resolveRowDocumentMatchPercent,
} from '../components/mailstage/documentMatching'
import Step7AddAccountForm from '../components/mailstage/Step7AddAccountForm'
import Step7AddAddressForm from '../components/mailstage/Step7AddAddressForm'
import { formatEuroDE, formatMoneyDE, parseMoneyDE } from '../lib/currencyFormat'
import { useBatchStatus } from '../app/BatchStatusContext'
import { ClassificationWorkspace } from './email_import/ClassificationWorkspace'
import { DocTypeBuzzwordInlinePanel } from './email_import/DocTypeBuzzwordInlinePanel'
import { DocumentViewTabs } from './email_import/DocumentViewTabs'
import { StageItemDetailPanel } from './email_import/StageItemDetailPanel'
import { ReclassifyDialog } from '../tools/reclassify/ReclassifyDialog'
import { DocumentFormRenderer } from '../features/document-forms/DocumentFormRenderer'
import { invoiceIncomingFormModule, FIELD_ORDER as INVOICE_FIELD_ORDER, FINALIZE_REQUIRED_FIELDS, buildInvoiceBezugFieldMeta } from '../forms/invoice_form'
import { invoiceAttachmentFormModule } from '../features/document-forms/invoiceAttachmentForm'
import { resolveDocumentFormModule } from '../features/document-forms/registry'
import { TIMESHEET_SUBTYPE_LABELS } from '../features/document-forms/timesheetForm'
import { CONTRACT_SUBTYPE_LABELS } from '../features/document-forms/contractForm'
import {
  createEntityModalTitle,
  orderedCreateEntityFields,
} from './email_import/adding_while_classification'

const ENTITY_OPTIONS = [
  { value: 'unknown', label: 'Unbekannt' },
  { value: 'subunternehmer', label: 'Subunternehmer' },
  { value: 'kunde', label: 'Kunde' },
  { value: 'kundenkontakt', label: 'Kundenkontakt' },
  { value: 'mandant', label: 'Mandant' },
  { value: 'finanzamt', label: 'Finanzamt' },
  { value: 'finanzamtkontakt', label: 'Finanzamtkontakt' },
  { value: 'lieferant', label: 'Lieferant' },
  { value: 'lieferantenkontakt', label: 'Lieferantenkontakt' },
  { value: 'other_contact', label: 'Sonstiger Kontakt' },
]
const MATCHING_HIERARCHY_STEPS = [
  { key: 'entity', label: 'Entität' },
  { key: 'prematch_entity', label: 'Prematch Entität' },
  { key: 'prematch_contact', label: 'Prematch Kontakt' },
  { key: 'mail_classification', label: 'Klassifizierung Mail' },
]

function matchingHierarchyStep(row) {
  const fieldStatus = deriveMailMatchingFieldStatus(row, [])
  if (fieldStatus.entity_kind !== 'match') return 1
  if (fieldStatus.prematch_entity_id !== 'match') return 2
  if (fieldStatus.prematch_contact_id === 'no_match') return 3
  if (fieldStatus.mail_classification !== 'match') return 4
  return 5
}

const MATCHING_STATUS_OPTIONS = [
  { value: 'needs_review', label: 'Pruefen' },
  { value: 'matched', label: 'Gematcht' },
  { value: 'unmatched', label: 'Offen' },
  { value: 'not_relevant', label: 'Nicht relevant' },
]
const UI_REVISION = 'email-stage-recovery-r2'
const BATCH_MAX = 50
const TABLE_SELECT_CLASS =
  'w-full rounded border border-border-glow/70 bg-bg-base/70 px-1.5 py-1 text-[10px] text-text-primary outline-none'
const MATCHING_SELECT_CLASS =
  'w-full min-w-[240px] rounded border border-border-glow/70 bg-bg-base/70 px-2 py-1.5 text-[11px] text-text-primary outline-none'

function formatDate(value) {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleDateString('de-DE')
}

function clip(value, max = 140) {
  const text = (value || '').trim()
  if (!text) return '—'
  if (text.length <= max) return text
  return `${text.slice(0, max)}…`
}

const FULL_INVOICE_DOC_CODES = new Set([
  'subcontractor_invoice',
  'supplier_invoice',
  'ausgangsrechnung',
  'eingangsrechnung_subunternehmer',
  'eingangsrechnung_lieferant',
])

const TIMESHEET_DOC_CODES = new Set([
  'subcontractor_timesheet',
  'customer_timesheet',
  'internal_timesheet',
  'stundenzettel',
])

const SCHEIN_DOC_CODES = new Set([
  'a1',
  'first_aid_certificate',
  'trade_registration',
  'forklift_license',
  'lift_platform_license',
  'welder_pass',
  'insurance',
  'tax_certificate',
  'other_proof',
  'su_scheine',
])

const CONTRACT_DOC_CODES = new Set([
  'contract',
  'werkvertrag',
  'rahmenvertrag',
  'nda',
  'contract_amendment',
  'equipmentliste',
  'ehs_terms',
  'agb_subcontractor',
  'workpackage',
])

const NON_INVOICE_DOC_CODES = new Set([
  ...TIMESHEET_DOC_CODES,
  ...SCHEIN_DOC_CODES,
  ...CONTRACT_DOC_CODES,
  'purchase_order',
  'order_attachment',
  'contract_attachment',
  'bank_statement',
  'construction_plan',
  'other',
])

function isInvoiceClassification(classification, targetTable) {
  const key = String(classification || '').trim().toLowerCase()
  if (key === 'invoice_attachment') return false
  if (NON_INVOICE_DOC_CODES.has(key)) return false
  if (FULL_INVOICE_DOC_CODES.has(key)) return true
  const target = String(targetTable || '').trim().toLowerCase()
  if (target === 'documents_invoices') return true
  return (key.includes('invoice') || key.includes('eingangsrechnung')) && key !== 'invoice_attachment'
}

function effectiveAttachmentDocType(attachment, row, attachments) {
  const attCls = String(
    attachment?.extracted_classification
    || attachment?.classification_hint
    || '',
  ).trim()
  if (attCls) return attCls
  if (rowHasMultipleAttachments(row, attachments)) return ''
  return String(row?.classification_type || '').trim()
}

function attachmentClassificationType(attachment, row, attachments) {
  return effectiveAttachmentDocType(attachment, row, attachments)
}

function isRechnungsanhangContext(row, attachment, attachments) {
  return effectiveAttachmentDocType(attachment, row, attachments) === 'invoice_attachment'
}

function isTimesheetContext(row, attachment, attachments) {
  const code = String(effectiveAttachmentDocType(attachment, row, attachments) || '').trim().toLowerCase()
  return TIMESHEET_DOC_CODES.has(code)
}

function isFullInvoiceContext(row, attachment, attachments) {
  const code = String(effectiveAttachmentDocType(attachment, row, attachments) || '').trim().toLowerCase()
  if (code) {
    if (code === 'invoice_attachment') return false
    if (NON_INVOICE_DOC_CODES.has(code)) return false
    if (FULL_INVOICE_DOC_CODES.has(code)) return true
    return code.includes('invoice') || code.includes('eingangsrechnung')
  }
  return isInvoiceClassification(row?.classification_type, row?.classification_target_table)
}

function isOutgoingInvoiceContext(row, attachment, attachments) {
  const code = String(effectiveAttachmentDocType(attachment, row, attachments) || '').trim().toLowerCase()
  if (code === 'ausgangsrechnung') return true
  const direction = String(row?.direction || row?.matching_reasons?.mail_direction || '').toLowerCase()
  return direction === 'sent'
}

function rowHasMultipleAttachments(row, attachments) {
  if (Array.isArray(attachments) && attachments.length > 1) return true
  return Number(row?.attachment_count || 0) > 1
}

function buildDocumentFormValues(module, attachment) {
  const prefill = attachment?.document_prefill || {}
  const features = attachment?.extracted_features || {}
  const typed = features?.typed_extraction?.fields || {}
  const values = {}
  for (const key of module.fieldOrder) {
    values[key] = prefill[key] ?? typed[key] ?? ''
  }
  if ('total_hours' in values && !values.total_hours) {
    values.total_hours = prefill.hours_total ?? typed.hours_total ?? ''
  }
  if ('worker_name' in values && !values.worker_name) {
    values.worker_name = prefill.worker_name ?? typed.worker_name ?? ''
  }
  return values
}

function buildDocumentFieldMeta(attachment) {
  const base = { ...(attachment?.document_field_meta || {}) }
  const prefill = attachment?.document_prefill || {}
  const matches = Array.isArray(prefill.worker_matches) ? prefill.worker_matches : []
  const options = []
  const seen = new Set()
  for (const m of matches) {
    for (const cand of (Array.isArray(m?.candidates) ? m.candidates : [])) {
      const id = String(cand?.contractor_id || '')
      if (!id || seen.has(id)) continue
      seen.add(id)
      options.push({ value: id, label: `${cand?.label || id} (${cand?.score ?? ''})` })
    }
  }
  if (options.length) {
    base.worker_entity_id = { ...(base.worker_entity_id || {}), options }
  }
  return base
}

function documentFormLabelForType(docTypeCode) {
  const code = String(docTypeCode || '').trim().toLowerCase()
  if (TIMESHEET_DOC_CODES.has(code)) return 'Stundenzettel-Felder'
  if (SCHEIN_DOC_CODES.has(code)) return 'Schein-Felder'
  return 'Dokument-Felder'
}

function subcontractorCompleteness(contractor) {
  const required = [
    ['contractor_name', 'Name'],
    ['contractor_email', 'E-Mail'],
    ['contractor_street', 'Strasse'],
    ['contractor_house_number', 'Hausnummer'],
    ['contractor_postal_code', 'PLZ'],
    ['contractor_city', 'Ort'],
  ]
  const missing = required
    .filter(([field]) => !String(contractor?.[field] || '').trim())
    .map(([, label]) => label)
  return {
    filled: required.length - missing.length,
    total: required.length,
    missing,
  }
}

function inferSenderCountry(suggestion = {}, row = null) {
  const existing = String(suggestion.sender_country || '').trim()
  if (existing) return existing
  const blob = `${suggestion.sender_email || row?.sender_email || ''} ${suggestion.sender_company || ''}`.toLowerCase()
  if (blob.includes('.pl') || blob.includes('polska') || blob.includes('poland')) return 'Polen'
  return 'Deutschland'
}

function formatApiDetail(detail) {
  if (!detail) return 'unbekannt'
  if (typeof detail === 'string') return detail
  if (typeof detail !== 'object') return String(detail)
  const code = String(detail.code || '').trim()
  const message = String(detail.message || '').trim()
  const missing = Array.isArray(detail.missing_fields) ? detail.missing_fields.filter(Boolean) : []
  const flags = Array.isArray(detail.validation_flags) ? detail.validation_flags.filter(Boolean) : []
  const actualScore =
    typeof detail.actual_score === 'number' && Number.isFinite(detail.actual_score) ? detail.actual_score : null
  const requiredScore =
    typeof detail.required_score === 'number' && Number.isFinite(detail.required_score) ? detail.required_score : null
  const extraParts = []
  if (missing.length) extraParts.push(`fehlend: ${missing.join(', ')}`)
  if (flags.length) extraParts.push(`flags: ${flags.join(', ')}`)
  if (actualScore != null && requiredScore != null) {
    extraParts.push(`score: ${(actualScore * 100).toFixed(1)}% < ${(requiredScore * 100).toFixed(1)}%`)
  }
  const base = message || code || 'unbekannt'
  return extraParts.length ? `${base} (${extraParts.join(' | ')})` : base
}

function attachmentKind(attachment) {
  const mime = (attachment?.mime_type || '').toLowerCase()
  const name = (attachment?.attachment_name || '').toLowerCase()
  const isImage = mime.startsWith('image/') || /\.(png|jpg|jpeg|gif|webp|bmp)$/i.test(name)
  const isPdf = mime.includes('pdf') || /\.pdf$/i.test(name)
  if (attachment?.preview_pdf_available) return 'pdf'
  if (isImage) return 'image'
  if (isPdf) return 'pdf'
  return 'other'
}

function isSpreadsheetAttachment(attachment) {
  const name = (attachment?.attachment_name || '').toLowerCase()
  const mime = (attachment?.mime_type || '').toLowerCase()
  return name.endsWith('.xls') || name.endsWith('.xlsx') || mime.includes('spreadsheet') || mime.includes('excel')
}

function isPdfAttachment(attachment) {
  const mime = (attachment?.mime_type || '').toLowerCase()
  const name = (attachment?.attachment_name || '').toLowerCase()
  return mime.includes('pdf') || /\.pdf$/i.test(name)
}

function isPdfNoTextLayerAttachment(attachment) {
  if (!attachment?.text_is_empty || !isPdfAttachment(attachment)) return false
  const ocr = String(attachment?.ocr_status || '').toLowerCase()
  const analysis = String(attachment?.analysis_status || '').toLowerCase()
  return ['queued', 'failed', 'pending', 'processing'].includes(ocr)
    || ['pending', 'processing'].includes(analysis)
}

function qualityBadgeClass(quality) {
  if (quality === 'green') return 'rounded px-1.5 py-0.5 text-[10px] bg-success/20 text-success'
  if (quality === 'yellow') return 'rounded px-1.5 py-0.5 text-[10px] bg-warning/20 text-warning'
  if (quality === 'red') return 'rounded px-1.5 py-0.5 text-[10px] bg-danger/20 text-danger'
  return 'rounded px-1.5 py-0.5 text-[10px] bg-bg-base/40 text-text-muted'
}

function storageConceptBadgeClass(status) {
  if (status === 'green') return 'rounded px-1.5 py-0.5 text-[10px] bg-success/20 text-success'
  if (status === 'yellow') return 'rounded px-1.5 py-0.5 text-[10px] bg-warning/20 text-warning'
  if (status === 'red') return 'rounded px-1.5 py-0.5 text-[10px] bg-danger/20 text-danger'
  return 'rounded px-1.5 py-0.5 text-[10px] bg-bg-base/40 text-text-muted'
}

function attachmentBlobErrorText(err) {
  const status = err?.response?.status
  if (status === 401) {
    return 'Session abgelaufen (401). Bitte kurz neu anmelden oder Seite neu laden.'
  }
  if (status === 404) {
    return 'Datei im Stage-Speicher nicht gefunden (404). Bitte "Fehlende Anhänge reparieren" ausführen.'
  }
  return err?.message || 'Viewer konnte nicht geladen werden.'
}

function phaseProgressPercent(phase) {
  const processed = Number(phase?.processed || 0)
  const total = Number(phase?.total || 0)
  if (!Number.isFinite(total) || total <= 0) return 0
  return Math.max(0, Math.min(100, Math.round((processed / total) * 100)))
}

// User-edit fields that must always win over poll snapshots. If the user
// changed any of these via a select, the local value is the source of truth
// until the backend live-log explicitly confirms the same value.
const USER_EDIT_FIELDS = [
  'classification_type',
  'entity_kind',
  'prematch_entity_id',
  'prematch_label',
  'matching_status',
]

function isStageItemMissingCommitError(message) {
  const text = String(message || '').trim().toLowerCase()
  return text === 'stage item not found' || text === 'stage_item_not_found'
}

function stageItemMissingCommitMessage() {
  return 'Mail nicht mehr in Stage (bereits committet oder veraltet — Zeile wird ausgeblendet)'
}

function rowHasAttachments(row) {
  return Number(row?.attachment_count || 0) > 0
}

function stageRowAttachmentLabel(row) {
  const count = Number(row?.attachment_count || 0)
  if (count > 0) return `${count} Anhänge`
  if (rowHasAttachments(row)) return 'mit Anhängen'
  return '0 Anhänge'
}

function sortRowsByPinnedOrder(rows, orderById) {
  return [...rows].sort((a, b) => {
    const aId = String(a.id || '')
    const bId = String(b.id || '')
    const aOrder = orderById.has(aId) ? orderById.get(aId) : Number.MAX_SAFE_INTEGER
    const bOrder = orderById.has(bId) ? orderById.get(bId) : Number.MAX_SAFE_INTEGER
    if (aOrder !== bOrder) return aOrder - bOrder
    return aId.localeCompare(bId)
  })
}

function isLiveMailProcessingComplete(liveItem) {
  if (String(liveItem?.mail_state || '') === 'already_committed') return false
  const stageItemId = String(liveItem?.stage_item_id || '').trim()
  if (!stageItemId) return false
  const checks = Array.isArray(liveItem?.checks) ? liveItem.checks : []
  const checksDone = Number(liveItem?.checks_done || 0)
  const checksTotal = Number(liveItem?.checks_total || 0)
  if (checksTotal > 0 && checksDone >= checksTotal) return true
  const checkDone = (name) => {
    const row = checks.find((check) => check.name === name)
    const status = String(row?.status || '')
    return status === 'done' || status === 'skipped' || status === 'failed'
  }
  const required = [
    'stage_lookup',
    'attachment_fetch',
    'mail_entity_match',
    'mail_classification',
    'doc_classification',
    'doc_entity_match',
    'master_data_prep',
    'persist',
  ]
  if (Number(liveItem?.attachment_count || 0) > 0) {
    required.splice(2, 0, 'ocr', 'ocr_enrichment')
  }
  const legacyOk = (name) => {
    if (name === 'doc_entity_match' || name === 'mail_entity_match') {
      const row = checks.find((check) => check.name === 'entity_match')
      const status = String(row?.status || '')
      return status === 'done' || status === 'skipped' || status === 'failed'
    }
    return false
  }
  return required.every((name) => checkDone(name) || legacyOk(name))
}

function shouldShowStageRow(row, liveMail, runStatus) {
  const id = String(row?.id || '').trim()
  if (!id) return false
  if (liveMail) return isLiveMailProcessingComplete(liveMail)
  return runStatus !== 'running'
}


function livePipelineIncompleteReasons(liveItem) {
  if (!liveItem || isLiveMailProcessingComplete(liveItem)) return []
  const checks = Array.isArray(liveItem?.checks) ? liveItem.checks : []
  const pending = checks.filter((check) => {
    const status = String(check?.status || '')
    return status && status !== 'done' && status !== 'skipped' && status !== 'failed'
  })
  if (!pending.length) return ['pipeline_incomplete']
  return pending.map((check) => `pipeline:${String(check.name || 'check')}`)
}

const STAGE_READY_REASON_LABELS = {
  no_documents: 'Anhänge fehlen',
  ocr_not_ready: 'OCR offen',
  classification_not_ready: 'Klassifizierung offen',
  matching_not_matched: 'Matching nicht 100%',
  entity_kind_missing: 'Entität fehlt',
  prematch_entity_missing: 'Prematch-Entität fehlt',
  contact_create_suggested: 'Kontakt anlegen vorgeschlagen',
  contact_missing: 'Kein Ansprechpartner verknüpft',
  identity_conflict: 'Identitäts-Konflikt',
  batch_invoice_forward: 'Mehrere Rechnungen (Batch-Forward)',
  mail_classification_missing: 'Mail-Klassifizierung fehlt',
  mail_classification_invalid: 'Mail-Klassifizierung ungültig',
  invoice_finalize_incomplete: 'Rechnungsfelder offen',
  pipeline_incomplete: 'Pipeline läuft/noch nicht fertig',
  'pipeline:ocr': 'OCR läuft',
  'pipeline:ocr_enrichment': 'OCR-Anreicherung läuft',
  'pipeline:persist': 'Speichern läuft',
  'pipeline:mail_classification': 'Mail-Klassifizierung läuft',
  'pipeline:doc_classification': 'Dok-Klassifizierung läuft',
  'pipeline:mail_entity_match': 'Entity-Match läuft',
  'pipeline:doc_entity_match': 'Dok-Entity-Match läuft',
  'pipeline:master_data_prep': 'Stammdaten-Vorbereitung läuft',
}

function formatStageReadyReasons(row, liveItem = null) {
  const pipelineStale = Boolean(
    liveItem
    && row?.matching_status === 'matched'
    && row?.ocr_ready
    && !liveItem?.is_ready_for_stage_list,
  )
  const codes = new Set([
    ...(Array.isArray(row?.stage_ready_reason_codes) ? row.stage_ready_reason_codes : []),
    ...(pipelineStale ? [] : livePipelineIncompleteReasons(liveItem)),
  ])
  if (!codes.size) {
    return row?.is_ready_for_stage_list ? 'Commit bereit' : '—'
  }
  return [...codes]
    .map((code) => STAGE_READY_REASON_LABELS[code] || code.replace(/_/g, ' '))
    .join(' · ')
}

function folderDisplayLabel(row) {
  const direction = String(row?.direction || row?.matching_reasons?.mail_direction || '').toLowerCase()
  if (direction === 'sent') return 'Postausgang'
  const folderText = String(row?.source_folder_path || row?.source_folder_name || row?.source_folder_id || '')
  if (/gesendet|sent items|postausgang|\/sent\//i.test(folderText)) return 'Postausgang'
  return row?.source_folder_name || row?.source_folder_path || row?.source_folder_id || '—'
}

function rowDetectedMailClassificationLabel(row, documentTypes = []) {
  const mailCode = resolveMailClassificationCodeForRow(row, documentTypes)
  if (!mailCode) return null
  const label = String(
    row?.matching_reasons?.mail_classification_label
    || row?.mail_matching_preview?.mail_classification_label
    || mailClassificationLabel(documentTypes, mailCode)
    || '',
  ).trim()
  return label && label !== '—' ? label : null
}

function mergeMatchingReasons(...layers) {
  const merged = {}
  for (const layer of layers) {
    if (!layer || typeof layer !== 'object') continue
    Object.assign(merged, layer)
  }
  return merged
}

/**
 * Contact-aware preview merge: use the primary preview as base, but fill in a
 * missing prematch_contact_id from fallback layers (e.g. DB reconnect snapshot).
 * This fixes the case where liveItem.mail_matching_preview wins via || but
 * carries prematch_contact_id: null even though the DB reconnect has a resolved contact.
 */
function mergeMailMatchingPreview(primary, ...fallbacks) {
  const base = primary || fallbacks.find(Boolean) || null
  if (!base || base.prematch_contact_id) return base
  for (const fb of fallbacks) {
    if (fb?.prematch_contact_id) {
      return {
        ...base,
        prematch_contact_id: fb.prematch_contact_id,
        prematch_contact_label: fb.prematch_contact_label ?? null,
        prematch_contact_inherited_from_entity: fb.prematch_contact_inherited_from_entity ?? false,
      }
    }
  }
  return base
}

function mergeStageDbAndLive(dbRow, liveRow) {
  if (!dbRow) return liveRow
  if (!liveRow) return dbRow
  return {
    ...dbRow,
    ...liveRow,
    matching_reasons: mergeMatchingReasons(dbRow.matching_reasons, liveRow.matching_reasons),
    matching_score: liveRow.matching_score ?? dbRow.matching_score,
    prematch_confidence: liveRow.prematch_confidence ?? dbRow.prematch_confidence,
    matching_quality: liveRow.matching_quality ?? dbRow.matching_quality,
    matching_status: liveRow.matching_status ?? dbRow.matching_status,
    invoice_fillable_count: Math.max(
      Number(dbRow.invoice_fillable_count || 0),
      Number(liveRow.invoice_fillable_count || 0),
    ),
    invoice_fillable_total: Math.max(
      Number(dbRow.invoice_fillable_total || 0),
      Number(liveRow.invoice_fillable_total || 0),
    ),
    document_fillable_count: dbRow.document_fillable_count ?? liveRow.document_fillable_count,
    document_fillable_total: dbRow.document_fillable_total ?? liveRow.document_fillable_total,
    ocr_done_count: dbRow.ocr_done_count ?? liveRow.ocr_done_count,
    ocr_failed_count: dbRow.ocr_failed_count ?? liveRow.ocr_failed_count,
    ocr_total_count: dbRow.ocr_total_count ?? liveRow.ocr_total_count,
    stage_ready_reason_codes: liveRow.stage_ready_reason_codes?.length
      ? liveRow.stage_ready_reason_codes
      : (dbRow.stage_ready_reason_codes || []),
    mail_matching_preview: mergeMailMatchingPreview(liveRow.mail_matching_preview, dbRow.mail_matching_preview),
    document_matching_summary: mergeDocumentMatchingSummary(
      liveRow.document_matching_summary,
      dbRow.document_matching_summary,
    ),
    is_ready_for_stage_list: liveRow.is_ready_for_stage_list ?? dbRow.is_ready_for_stage_list,
  }
}

function mapLiveItemToStageRow(liveItem, hydrated = {}, userEdit = null, matchingSnapshot = null) {
  const stageItemId = String(liveItem?.stage_item_id || hydrated?.id || '').trim()
  if (!stageItemId) return null
  const sender = String(liveItem?.sender || '').trim()
  const senderEmail = String(liveItem?.sender_email || hydrated?.sender_email || '').trim()
  const senderName = String(liveItem?.sender_name || hydrated?.sender_name || sender || '').trim()
  const liveAttachmentCount = Number(liveItem.attachment_count ?? 0)
  const hydratedAttachmentCount = Number(hydrated.attachment_count ?? 0)
  const attachmentCount = liveItem.attachment_count != null ? liveAttachmentCount : hydratedAttachmentCount
  const row = {
    id: stageItemId,
    message_id: liveItem.message_id,
    subject: liveItem.subject || hydrated.subject || '',
    sender_email: senderEmail || sender,
    sender_name: senderName,
    body_preview: liveItem.body_preview || hydrated.body_preview || '',
    body_text: liveItem.body_text || hydrated.body_text || '',
    body_html: liveItem.body_html || hydrated.body_html || '',
    body_content_type: liveItem.body_content_type || hydrated.body_content_type || '',
    received_at: liveItem.received_at || hydrated.received_at,
    classification_type: liveItem.classification_type || hydrated.classification_type || 'other',
    classification_label_de: liveItem.classification_label_de || hydrated.classification_label_de,
    classification_target_table: liveItem.classification_target_table || hydrated.classification_target_table,
    entity_kind: liveItem.entity_kind || hydrated.entity_kind || 'unknown',
    prematch_label: liveItem.prematch_label || hydrated.prematch_label,
    prematch_entity_id: liveItem.prematch_entity_id || hydrated.prematch_entity_id,
    matching_status: liveItem.matching_status || hydrated.matching_status || 'needs_review',
    matching_quality: liveItem.matching_quality || hydrated.matching_quality,
    matching_score: liveItem.matching_score ?? hydrated.matching_score,
    prematch_confidence: liveItem.prematch_confidence ?? hydrated.prematch_confidence,
    processing_state: liveItem.processing_state || hydrated.processing_state || 'staged',
    attachment_count: attachmentCount,
    has_attachments: attachmentCount > 0,
    ocr_ready: Boolean(liveItem.ocr_ready ?? hydrated.ocr_ready),
    is_ready_for_stage_list: Boolean(liveItem.is_ready_for_stage_list ?? hydrated.is_ready_for_stage_list),
    stage_ready_reason_codes: liveItem.stage_ready_reason_codes || hydrated.stage_ready_reason_codes || [],
    stage_processing_status: liveItem.stage_processing_status || hydrated.stage_processing_status || 'processing',
    document_fillable_count: hydrated.document_fillable_count,
    document_fillable_total: hydrated.document_fillable_total,
    ocr_done_count: hydrated.ocr_done_count,
    ocr_failed_count: hydrated.ocr_failed_count,
    ocr_total_count: hydrated.ocr_total_count,
    storage_concept_status: liveItem.storage_concept_status || hydrated.storage_concept_status,
    storage_concept_label: liveItem.storage_concept_label || hydrated.storage_concept_label,
    source_folder_id: liveItem.source_folder_id || hydrated.source_folder_id,
    source_folder_name: liveItem.source_folder_name || hydrated.source_folder_name,
    source_folder_path: liveItem.source_folder_path || hydrated.source_folder_path,
    direction: liveItem.direction || hydrated.direction,
    matching_reasons: mergeMatchingReasons(
      hydrated.matching_reasons,
      liveItem.matching_reasons,
      matchingSnapshot?.matching_reasons,
    ),
    mail_matching_preview: mergeMailMatchingPreview(
      matchingSnapshot?.mail_matching_preview,
      liveItem.mail_matching_preview,
      hydrated.mail_matching_preview,
    ),
    document_matching_summary: mergeDocumentMatchingSummary(
      liveItem.document_matching_summary,
      hydrated.document_matching_summary,
    ),
    invoice_fillable_count: Math.max(
      Number(liveItem.invoice_fillable_count || 0),
      Number(hydrated.invoice_fillable_count || 0),
    ),
    invoice_fillable_total: Math.max(
      Number(liveItem.invoice_fillable_total || 0),
      Number(hydrated.invoice_fillable_total || 0),
    ),
  }
  if (userEdit && userEdit.fields) {
    for (const key of USER_EDIT_FIELDS) {
      if (Object.prototype.hasOwnProperty.call(userEdit.fields, key)) {
        row[key] = userEdit.fields[key]
      }
    }
  }
  return row
}

function invoiceFieldStatusClass(state) {
  if (state === 'filled') return 'rounded px-1.5 py-0.5 text-[10px] bg-success/20 text-success'
  if (state === 'invalid') return 'rounded px-1.5 py-0.5 text-[10px] bg-danger/20 text-danger'
  if (state === 'needs_review') return 'rounded px-1.5 py-0.5 text-[10px] bg-warning/20 text-warning'
  return 'rounded px-1.5 py-0.5 text-[10px] bg-bg-base/40 text-text-muted'
}

function rowBatchConflictBadge(row) {
  const reasons = row?.matching_reasons || {}
  if (reasons.batch_invoice_forward) {
    return { label: 'Mehrere Rechnungen / Konflikt', tone: 'warning' }
  }
  if (reasons.attachment_class_conflict) {
    return { label: 'Anhang-Konflikt', tone: 'warning' }
  }
  return null
}

function partySourceLabel(source) {
  const map = {
    db_contractor: 'SU-DB',
    db_mandant_validated: 'Mandant-DB',
    db_mandant: 'Mandant-DB',
    db_mandant_contact_default: 'Kontakt-DB',
    db_mandant_contact_validated: 'Kontakt-DB',
    filename_hint: 'Dateiname',
    ocr: 'OCR',
    auto: 'Text',
    llm: 'LLM',
  }
  return map[String(source || '').trim()] || source || 'manual'
}

const MONEY_FIELDS = invoiceIncomingFormModule.moneyFields || new Set(['value_net_euro', 'value_vat_euro', 'value_gross_euro'])
const PERCENT_FIELDS = invoiceIncomingFormModule.percentFields || new Set(['value_vat_percent'])
const INVOICE_FORM_FIELD_ORDER = invoiceIncomingFormModule.fieldOrder
const INVOICE_ATTACHMENT_FORM_FIELD_ORDER = invoiceAttachmentFormModule.fieldOrder

const SU_SCHEINE_DOC_CODES = new Set([
  'a1',
  'first_aid_certificate',
  'trade_registration',
  'forklift_license',
  'welder_pass',
  'lift_platform_license',
  'insurance',
  'tax_certificate',
  'other_proof',
])

function formatMoneyField(value, currency = 'EUR') {
  if (value == null || value === '') return ''
  const parsed = parseMoneyDE(value)
  if (parsed == null) return String(value)
  return formatMoneyDE(parsed, currency)
}

function formatPercentField(value) {
  if (value == null || value === '') return ''
  const cleaned = String(value).replace(/[€zł\s]/g, '').trim()
  const parsed = parseMoneyDE(cleaned)
  if (parsed == null) return cleaned
  if (Math.abs(parsed - Math.round(parsed)) < 0.0001) return String(Math.round(parsed))
  return String(parsed).replace('.', ',')
}

function canonicalPercentField(value) {
  const cleaned = String(value || '').replace(/[€zł\s]/g, '').trim()
  const parsed = parseMoneyDE(cleaned)
  if (parsed == null) return value
  return String(parsed)
}

function invoiceMoneyLabel(fieldKey, currency = 'EUR') {
  const code = String(currency || 'EUR').toUpperCase()
  const labels = {
    value_net_euro: code === 'PLN' ? 'Netto PLN' : 'Netto EUR',
    value_vat_euro: code === 'PLN' ? 'USt PLN' : 'USt EUR',
    value_vat_percent: 'USt %',
    value_gross_euro: code === 'PLN' ? 'Brutto PLN' : 'Brutto EUR',
  }
  return labels[fieldKey] || INVOICE_FIELD_LABELS[fieldKey] || fieldKey
}

function canonicalMoneyField(value) {
  const parsed = parseMoneyDE(value)
  if (parsed == null) return value
  return parsed.toFixed(2)
}

const INVOICE_FIELD_LABELS = {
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

const CREATE_ENTITY_FIELD_LABELS = {
  contractor_first_name: 'Vorname',
  contractor_name: 'Nachname',
  sendercompany: 'Firma',
  senderstreet: 'Strasse',
  senderhausnr: 'Hausnummer',
  senderplz: 'PLZ',
  sendercity: 'Ort',
  sendercountry: 'Land',
  senderemail: 'E-Mail',
  contractor_email_alt_1: 'E-Mail (Alt 1)',
  contractor_email_alt_2: 'E-Mail (Alt 2)',
  contractor_id: 'Subunternehmer',
  customer_id: 'Kunde',
  supplier_id: 'Lieferant',
  first_name: 'Kontakt Vorname',
  last_name: 'Kontakt Nachname',
  phone: 'Telefon',
  position: 'Position',
}

function formatContactLabel(contact, parentName) {
  const person = `${contact.last_name || ''}${contact.first_name ? `, ${contact.first_name}` : ''}`.trim()
  if (parentName) return `${person} (${parentName})`
  return person || contact.email || contact.id
}

function formatSupplierLabel(s) {
  const company = String(s?.company || '').trim()
  if (company) return company
  const person = `${s?.first_name || ''} ${s?.name || ''}`.trim()
  return person || String(s?.name || '').trim() || String(s?.id || '')
}

function formatCustomerLabel(c) {
  return String(c?.company_name || '').trim() || String(c?.id || '')
}

function cleanContactNameToken(value) {
  return String(value || '').trim().replace(/^[,.\s]+|[,.\s]+$/g, '')
}

function titleCaseContactWord(value) {
  const text = cleanContactNameToken(value)
  if (!text) return ''
  return text.charAt(0).toUpperCase() + text.slice(1).toLowerCase()
}

function parseContactNameFields({ senderName, senderEmail, suggestionFirst, suggestionLast }) {
  let firstName = cleanContactNameToken(suggestionFirst)
  let lastName = cleanContactNameToken(suggestionLast)
  if (firstName || lastName) {
    return { firstName, lastName }
  }
  const display = cleanContactNameToken(senderName)
  if (display.includes(',')) {
    const [left, right] = display.split(',').map((part) => cleanContactNameToken(part))
    if (left && right) {
      return { firstName: titleCaseContactWord(right), lastName: titleCaseContactWord(left) }
    }
  }
  const parts = display.split(/\s+/).map(cleanContactNameToken).filter(Boolean)
  if (parts.length >= 2) {
    return {
      firstName: parts.slice(0, -1).map(titleCaseContactWord).join(' '),
      lastName: titleCaseContactWord(parts[parts.length - 1]),
    }
  }
  const email = String(senderEmail || '').trim().toLowerCase()
  if (email.includes('@')) {
    const local = email.split('@')[0]
    const match = local.match(/^([a-z0-9]+)[._-]([a-z0-9]+)(?:[._-]([a-z0-9]+))?$/i)
    if (match) {
      if (match[3]) {
        return {
          firstName: titleCaseContactWord(match[1]),
          lastName: titleCaseContactWord(`${match[2]} ${match[3]}`),
        }
      }
      return { firstName: titleCaseContactWord(match[1]), lastName: titleCaseContactWord(match[2]) }
    }
  }
  if (parts.length === 1) {
    return { firstName: '', lastName: titleCaseContactWord(parts[0]) }
  }
  return { firstName: '', lastName: display }
}

function resolveIdentityCustomerId(row) {
  const cands = Array.isArray(row?.matching_reasons?.identity_candidates)
    ? row.matching_reasons.identity_candidates
    : []
  for (const cand of cands) {
    if (cand?.kind === 'kunde' && cand?.entity_id) return String(cand.entity_id)
    if (
      cand?.kind === 'kundenkontakt'
      && cand?.parent_entity_kind === 'kunde'
      && cand?.parent_entity_id
    ) {
      return String(cand.parent_entity_id)
    }
  }
  return ''
}

function prematchDisplayLabel(row, entityOptionsByKindMap) {
  const entityId = String(row?.prematch_entity_id || '').trim()
  if (!entityId) return row?.prematch_label || '—'
  const choices = entityOptionsByKindMap[row?.entity_kind] || []
  const hit = choices.find((opt) => String(opt.id) === entityId)
  return hit?.label || row?.prematch_label || '—'
}

function enrichmentKey(rowId, index) {
  return `${rowId}:${index}`
}

function pendingEnrichmentsForRow(row) {
  return (row?.matching_reasons?.prepared_enrichments || []).filter((e) => {
    const status = String(e?.status || '').trim().toLowerCase()
    return !status || status === 'pending_review' || status === 'pending'
  })
}

function enrichmentsBlockCommit() {
  // Optional master-data enrichments (Step 7, e.g. add_account_data) are advisory and
  // never block the commit. They are applied via their own dedicated inline form
  // (formsApi.submit). Kept as a stable no-op so callers/UX wiring stay unchanged.
  return false
}

function rowCommitEligible(row, forceCommitOverrides = {}) {
  if (forceCommitOverrides[row?.id]) return true
  const preview = row?.mail_matching_preview || {}
  const reasons = row?.matching_reasons || {}
  const eligible = preview.commit_eligible ?? reasons.commit_eligible
  if (eligible === false) return false
  return true
}

function identityBlocksCommit(row, forceCommitOverrides = {}) {
  return !rowCommitEligible(row, forceCommitOverrides)
}

function commitBlockReason(row, approvedMap = {}, forceCommitOverrides = {}) {
  if (forceCommitOverrides?.[row?.id]) return ''
  const reasons = []
  if (enrichmentsBlockCommit(row, approvedMap)) {
    reasons.push('Stammdaten (Step 7) nicht freigegeben')
  }
  if (identityBlocksCommit(row, forceCommitOverrides)) {
    const preview = row?.mail_matching_preview || {}
    const gaps = Array.isArray(preview.match_gaps) ? preview.match_gaps : []
    const gapLabels = gaps
      .map((code) => STAGE_READY_REASON_LABELS[code] || String(code).replace(/_/g, ' '))
      .filter(Boolean)
    if (gapLabels.length) {
      reasons.push(...gapLabels)
    } else {
      reasons.push('Matching nicht vollständig')
    }
  }
  return [...new Set(reasons)].join(' · ')
}

export function EmailImportWizardPage() {
  const qc = useQueryClient()
  const [q, setQ] = useState('')
  const [classificationType, setClassificationType] = useState('')
  const [entityKind, setEntityKind] = useState('')
  const [matchingStatus, setMatchingStatus] = useState('')
  const [attachmentFilter, setAttachmentFilter] = useState('')
  const [sourceFolderId, setSourceFolderId] = useState('')
  const [stageViewMode, setStageViewMode] = useState('all')
  const { open: batchStatusOpen, setSummary: setBatchStatusSummary } = useBatchStatus()
  const [notice, setNoticeState] = useState('')
  const setNotice = useCallback((message) => {
    const line = String(message || '').trim()
    if (!line) return
    const stamp = new Date().toLocaleTimeString('de-DE', { hour12: false })
    setNoticeState((prev) => {
      const merged = prev ? `${prev}\n[${stamp}] ${line}` : `[${stamp}] ${line}`
      const rows = merged.split('\n')
      return rows.length > 250 ? rows.slice(rows.length - 250).join('\n') : merged
    })
  }, [])
  const [commitResult, setCommitResult] = useState(null)
  const [commitProgress, setCommitProgress] = useState(null)
  const [commitInFlight, setCommitInFlight] = useState(false)
  const [approvedEnrichments, setApprovedEnrichments] = useState({})
  const [forceCommitOverrides, setForceCommitOverrides] = useState({})
  const [matchingSnapshotById, setMatchingSnapshotById] = useState({})
  const commitInFlightRef = useRef(false)
  const [expandedId, setExpandedId] = useState(null)
  const [selectedIds, setSelectedIds] = useState(() => new Set())
  const [iaspMarkedIds, setIaspMarkedIds] = useState(() => new Set())
  const [selectedAttachment, setSelectedAttachment] = useState(null)
  const [activeAnalyzeAttachmentId, setActiveAnalyzeAttachmentId] = useState(null)
  const [splitPreselect, setSplitPreselect] = useState({})
  const [createEntityForm, setCreateEntityForm] = useState(null)
  const [invoiceForm, setInvoiceForm] = useState(null)
  const [invoiceAttachmentForm, setInvoiceAttachmentForm] = useState(null)
  const [documentForm, setDocumentForm] = useState(null)
  // Per-attachment draft cache so edits survive attachment switching (page-split
  // yields many attachments). Keyed by attachment id.
  const [documentDraftsByAttachmentId, setDocumentDraftsByAttachmentId] = useState({})
  const [reclassifyDialog, setReclassifyDialog] = useState(null)
  const [hydratedById, setHydratedById] = useState({})
  // Local user edits per stage item — these always win over Live-Log polls so
  // the table never snaps a manual select back to a stale poll snapshot.
  // Shape: { [stageItemId]: { fields: { classification_type?, entity_kind?, ... } } }
  const [userEditsById, setUserEditsById] = useState({})
  const [dismissedStageIds, setDismissedStageIds] = useState(() => new Set())
  // Session-pinned row order: first time a stage item appears it keeps its slot
  // for the whole run session — matching/classification edits must never reshuffle.
  const stageRowOrderRef = useRef(new Map())
  const stageRowOrderCounterRef = useRef(0)
  const lastPinnedRunIdRef = useRef(null)
  // runId is session-only for the active scan progress + live list.
  const [runId, setRunId] = useState(null)
  useEffect(() => {
    if (runId === lastPinnedRunIdRef.current) return
    stageRowOrderRef.current = new Map()
    stageRowOrderCounterRef.current = 0
    lastPinnedRunIdRef.current = runId
  }, [runId])
  useEffect(() => {
    // One-time legacy cleanup of stale runId persistence from older builds.
    try {
      window.localStorage.removeItem('mailstage.lastRunId')
    } catch {
      // ignore storage access issues
    }
  }, [])

  const invalidateRunLiveQueries = useCallback(() => {
    if (!runId) return
    qc.invalidateQueries({ queryKey: ['email-stage-run-live-log', runId] })
    qc.invalidateQueries({ queryKey: ['email-stage-run-reconnect', runId] })
  }, [qc, runId])

  const invalidatePostCommitDomainQueries = useCallback(() => {
    qc.invalidateQueries({ queryKey: ['documents-invoices-list'] })
    qc.invalidateQueries({ queryKey: ['documents-invoices-sub-list'] })
  }, [qc])

  const prematchListsEnabled = true
  const contractorsQuery = useQuery({
    queryKey: ['contractors-for-email-prematch'],
    queryFn: contractorsApi.list,
    enabled: prematchListsEnabled,
  })
  const customersQuery = useQuery({
    queryKey: ['customers-for-email-prematch'],
    queryFn: () => customersApi.list({}),
    enabled: prematchListsEnabled,
  })
  const mandantsQuery = useQuery({
    queryKey: ['mandants-for-email-prematch'],
    queryFn: () => mandantsApi.list({}),
    enabled: prematchListsEnabled,
  })
  const suppliersQuery = useQuery({
    queryKey: ['suppliers-for-email-prematch'],
    queryFn: () => suppliersApi.list({}),
    enabled: prematchListsEnabled,
  })
  const customerContactsQuery = useQuery({
    queryKey: ['customer-contacts-for-email-prematch'],
    queryFn: () => customerContactsApi.list({}),
    enabled: prematchListsEnabled,
  })
  const supplierContactsQuery = useQuery({
    queryKey: ['supplier-contacts-for-email-prematch'],
    queryFn: () => supplierContactsApi.list({}),
    enabled: prematchListsEnabled,
  })
  const contractorContactsQuery = useQuery({
    queryKey: ['contractor-contacts-for-email-prematch'],
    queryFn: () => contractorContactsApi.list({}),
    enabled: prematchListsEnabled,
  })
  const mandantContactsQuery = useQuery({
    queryKey: ['mandant-contacts-for-email-prematch'],
    queryFn: () => mandantContactsApi.list({}),
    enabled: prematchListsEnabled,
  })
  const finanzamtOfficesQuery = useQuery({
    queryKey: ['finanzamt-offices-for-email-prematch'],
    queryFn: () => finanzenApi.finanzamt.listOffices({}),
    enabled: prematchListsEnabled,
  })
  const finanzamtContactsQuery = useQuery({
    queryKey: ['finanzamt-contacts-for-email-prematch'],
    queryFn: () => finanzenApi.finanzamt.listContacts({}),
    enabled: prematchListsEnabled,
  })
  const otherContactsQuery = useQuery({
    queryKey: ['other-contacts-for-email-prematch'],
    queryFn: () => contactsApi.listOther({}),
    enabled: prematchListsEnabled,
  })
  const documentTypesQuery = useQuery({
    queryKey: ['document-types-for-email-stage'],
    queryFn: documentsApi.documentTypes,
  })

  const preflightMutation = useMutation({
    mutationFn: emailStageApi.preflight,
    onSuccess: (data) => setNotice(`Preflight OK: ${data.mailbox}`),
    onError: (err) => setNotice(`Preflight Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`),
  })
  const startRunMutation = useMutation({
    // Queue mode: process pending mail_to_classify entries (not full Graph scan).
    mutationFn: () => emailStageApi.startRun({ mode: 'queue', top: 50, reset_stage: false }),
    onMutate: () => {
      setSelectedIds(new Set())
      setExpandedId(null)
      setSelectedAttachment(null)
      setDismissedStageIds(new Set())
      setHydratedById({})
      setUserEditsById({})
      setStageViewMode('all')
    },
    onSuccess: (data) => {
      setRunId(data.id)
      setNotice(`Queue-Run gestartet: Run ${data.id}`)
      qc.invalidateQueries({ queryKey: ['email-stage-queue-stats'] })
    },
    onError: async (err) => {
      const detail = err?.response?.data?.detail || err?.message || 'unbekannt'
      setNotice(`Start Fehler: ${detail}`)
      if (err?.response?.status === 409) {
        try {
          const active = await emailStageApi.activeRun()
          if (active?.id) {
            setRunId(active.id)
            setNotice(`Aktiver Run übernommen: ${active.id}`)
          }
        } catch {
          // no active run available
        }
      }
    },
  })

  const runQuery = useQuery({
    queryKey: ['email-stage-run', runId],
    queryFn: () => emailStageApi.getRun(runId),
    enabled: Boolean(runId),
    refetchInterval: (query) => {
      const status = query.state.data?.status
      return status === 'running' ? 2500 : false
    },
  })
  // Keep polling bounded to active run processing only.
  const runProgressQuery = useQuery({
    queryKey: ['email-stage-run-progress', runId],
    queryFn: () => emailStageApi.getRunProgress(runId),
    enabled: Boolean(runId),
    refetchInterval: () => {
      const status = String(runQuery.data?.status || '')
      if (status === 'running') return 2500
      return false
    },
  })
  const runLiveLogQuery = useQuery({
    queryKey: ['email-stage-run-live-log', runId],
    queryFn: () => emailStageApi.getRunLiveLog(runId),
    enabled: Boolean(runId),
    refetchInterval: runQuery.data?.status === 'running' ? 1500 : false,
  })

  const reconnectListQuery = useQuery({
    queryKey: ['email-stage-run-reconnect', runId],
    queryFn: () => emailStageApi.listItems({ limit: 500, offset: 0 }),
    enabled: Boolean(runId) && runQuery.data?.status !== 'running',
    refetchInterval: runQuery.data?.status === 'running' ? false : 12000,
  })

  const hydrationQuery = useQuery({
    queryKey: ['email-stage-item-hydration', expandedId],
    queryFn: async () => {
      const bundle = await emailStageApi.getClassificationBundle(expandedId)
      return {
        ...(bundle?.email || bundle?.stage_item || bundle),
        matching_reasons: bundle?.matching_reasons || {},
        direction: bundle?.matching_reasons?.mail_direction || bundle?.email?.direction,
      }
    },
    enabled: Boolean(expandedId),
  })

  useEffect(() => {
    if (!expandedId || !hydrationQuery.data) return
    setHydratedById((prev) => ({ ...prev, [expandedId]: hydrationQuery.data }))
  }, [expandedId, hydrationQuery.data])

  const pauseRunMutation = useMutation({
    mutationFn: () => emailStageApi.pauseRun(runId),
    onSuccess: (data) => {
      qc.invalidateQueries({ queryKey: ['email-stage-run', runId] })
      setNotice(`Run pausiert: ${data.id}`)
    },
    onError: (err) => setNotice(`Pause Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`),
  })

  const resumeRunMutation = useMutation({
    mutationFn: () => emailStageApi.resumeRun(runId, { top: 50 }),
    onSuccess: (data) => {
      qc.invalidateQueries({ queryKey: ['email-stage-run', runId] })
      setNotice(`Run fortgesetzt: ${data.id}`)
    },
    onError: (err) => setNotice(`Resume Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`),
  })

  const cancelRunMutation = useMutation({
    mutationFn: () => emailStageApi.cancelRun(runId),
    onSuccess: (data) => {
      qc.invalidateQueries({ queryKey: ['email-stage-run', runId] })
      setRunId(null)
      setNotice(`Run abgebrochen: ${data.id}`)
    },
    onError: (err) => setNotice(`Cancel Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`),
  })
  const cancelRunningRunsMutation = useMutation({
    mutationFn: (payload) => emailStageApi.cancelRunningRuns(payload),
    onSuccess: (data) => {
      setNotice(`Run-Cleanup: ${data.cancelled}/${data.running_before} laufende Runs beendet`)
      setRunId(null)
      qc.invalidateQueries({ queryKey: ['email-stage-run', runId] })
      qc.invalidateQueries({ queryKey: ['email-stage-run-progress', runId] })
      qc.invalidateQueries({ queryKey: ['email-stage-tracking'] })
    },
    onError: (err) => setNotice(`Run-Cleanup Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`),
  })

  const queueStatsQuery = useQuery({
    queryKey: ['email-stage-queue-stats'],
    queryFn: emailStageApi.queueStats,
    refetchInterval: runQuery.data?.status === 'running' ? 5000 : 15000,
  })

  const cronStateQuery = useQuery({
    queryKey: ['email-stage-cron-state'],
    queryFn: emailStageApi.cronState,
  })

  const kpiQuery = useQuery({
    queryKey: ['email-stage-kpis'],
    queryFn: emailStageApi.kpis,
  })
  const trackingQuery = useQuery({
    queryKey: ['email-stage-tracking'],
    queryFn: emailStageApi.tracking,
    enabled: runQuery.data?.status === 'running',
    refetchInterval: runQuery.data?.status === 'running' ? 8000 : false,
  })
  const timesheetConceptQuery = useQuery({
    queryKey: ['email-stage-timesheet-concept'],
    queryFn: emailStageApi.timesheetDomainConcept,
  })

  // Graph-Fallback: zeigt Anhänge direkt aus Graph wenn Stage-Item nicht gefunden
  const [graphPreviewMessageId, setGraphPreviewMessageId] = useState(null)
  const graphPreviewQuery = useQuery({
    queryKey: ['email-stage-graph-preview', graphPreviewMessageId],
    queryFn: () => emailStageApi.graphPreviewAttachments(graphPreviewMessageId),
    enabled: Boolean(graphPreviewMessageId),
    staleTime: 60_000,
    retry: 1,
  })

  // Stage-1 table: run-live only (never bootstrap staging DB on mount).
  const attachmentsQuery = useQuery({
    queryKey: ['email-stage-attachments', expandedId],
    queryFn: () => emailStageApi.listAttachments(expandedId),
    enabled: Boolean(expandedId),
    staleTime: 10_000,
    retry: 3,
    retryDelay: (attempt) => Math.min(4000, 800 * (attempt + 1)),
    refetchInterval: (query) => {
      if (runQuery.data?.status !== 'running') return false
      const rows = query.state.data || []
      const ocrPending = rows.some((row) => {
        const ocr = String(row?.ocr_status || '').toLowerCase()
        const analysis = String(row?.analysis_status || '').toLowerCase()
        return ocr !== 'done' || analysis === 'processing' || analysis === 'pending'
      })
      return ocrPending ? 15_000 : false
    },
    onSuccess: (rows) => {
      if (!expandedId || !rows?.length) return
      setSelectedAttachment((prev) => {
        if (prev?.id && rows.some((entry) => entry.id === prev.id)) return prev
        return rows[0]
      })
    },
  })

  function formatAttachmentsLoadError(err) {
    const detail = err?.response?.data?.detail
    if (detail) return formatApiDetail(detail)
    const message = String(err?.message || '').trim()
    if (/network error/i.test(message)) {
      return 'Verbindung zum Backend unterbrochen — bitte erneut laden (Backend evtl. neu gestartet).'
    }
    if (/timeout/i.test(message)) {
      return `${message} — Anhänge-Liste dauert zu lange; bitte erneut versuchen.`
    }
    return message || 'unbekannt'
  }

  const patchMutation = useMutation({
    mutationFn: ({ id, payload }) => emailStageApi.patchItem(id, payload),
    onMutate: ({ id, payload }) => {
      // Optimistic: lock the user-chosen values into local state so the next
      // Live-Log poll cannot snap them back to a stale snapshot.
      const idKey = String(id)
      const patchFields = {}
      for (const key of USER_EDIT_FIELDS) {
        if (Object.prototype.hasOwnProperty.call(payload || {}, key)) {
          patchFields[key] = payload[key]
        }
      }
      if (Object.keys(patchFields).length === 0) return
      setUserEditsById((prev) => {
        const previousFields = prev[idKey]?.fields || {}
        return {
          ...prev,
          [idKey]: { fields: { ...previousFields, ...patchFields } },
        }
      })
      if (Object.prototype.hasOwnProperty.call(patchFields, 'entity_kind')) {
        setMatchingSnapshotById((prev) => {
          const next = { ...prev }
          delete next[idKey]
          return next
        })
      }
    },
    onSuccess: (data, variables) => {
      // Reconcile only the fields the user actually patched — never let the
      // server overwrite unrelated selects (e.g. entity_kind when only prematch changed).
      const idKey = String(variables?.id || data?.id || '')
      const patchedKeys = Object.keys(variables?.payload || {})
      if (idKey && patchedKeys.length > 0) {
        setUserEditsById((prev) => {
          const previousFields = prev[idKey]?.fields || {}
          const merged = { ...previousFields }
          for (const key of USER_EDIT_FIELDS) {
            if (!patchedKeys.includes(key)) continue
            if (data && Object.prototype.hasOwnProperty.call(data, key)) {
              merged[key] = data[key]
            }
          }
          return { ...prev, [idKey]: { fields: merged } }
        })
      }
      if (idKey && data && (data.mail_matching_preview || data.matching_reasons)) {
        setMatchingSnapshotById((prev) => ({
          ...prev,
          [idKey]: {
            mail_matching_preview: data.mail_matching_preview ?? prev[idKey]?.mail_matching_preview,
            matching_reasons: data.matching_reasons ?? prev[idKey]?.matching_reasons,
          },
        }))
      }
      if (expandedId) {
        qc.invalidateQueries({ queryKey: ['email-stage-item-hydration', expandedId] })
        if (patchedKeys.includes('classification_type')) {
          qc.invalidateQueries({ queryKey: ['email-stage-attachments', expandedId] })
        }
        if (patchedKeys.includes('entity_kind')) {
          qc.invalidateQueries({ queryKey: ['email-stage-classification-bundle', expandedId] })
        }
      }
    },
    onError: (err) =>
      setNotice(`Update Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`),
  })

  const researchQuery = useQuery({
    queryKey: ['email-stage-research', expandedId],
    queryFn: () => emailStageApi.crossResearch(expandedId),
    enabled: Boolean(expandedId),
  })

  const classificationBundleQuery = useQuery({
    queryKey: ['email-stage-classification-bundle', expandedId],
    queryFn: () => emailStageApi.getClassificationBundle(expandedId),
    enabled: Boolean(expandedId),
    staleTime: 4000,
  })

  const actionEventsQuery = useQuery({
    queryKey: ['email-stage-action-events', expandedId],
    queryFn: () => emailStageApi.actionEvents(expandedId),
    enabled: Boolean(expandedId),
  })

  const applyActionMutation = useMutation({
    mutationFn: ({ id, action_type, payload }) => emailStageApi.applyAction(id, { action_type, payload }),
    onSuccess: (response, variables) => {
      invalidateRunLiveQueries()
      qc.invalidateQueries({ queryKey: ['email-stage-archive'] })
      qc.invalidateQueries({ queryKey: ['email-stage-research', expandedId] })
      qc.invalidateQueries({ queryKey: ['email-stage-action-events', expandedId] })
      qc.invalidateQueries({ queryKey: ['email-stage-attachments', expandedId] })
      qc.invalidateQueries({ queryKey: ['contractors-for-email-prematch'] })
      qc.invalidateQueries({ queryKey: ['contractors'] })
      qc.invalidateQueries({ queryKey: ['customers-for-email-prematch'] })
      qc.invalidateQueries({ queryKey: ['suppliers-for-email-prematch'] })
      qc.invalidateQueries({ queryKey: ['customer-contacts-for-email-prematch'] })
      qc.invalidateQueries({ queryKey: ['supplier-contacts-for-email-prematch'] })
      qc.invalidateQueries({ queryKey: ['finanzamt-offices-for-email-prematch'] })
      qc.invalidateQueries({ queryKey: ['finanzamt-contacts-for-email-prematch'] })
      qc.invalidateQueries({ queryKey: ['other-contacts-for-email-prematch'] })
      const item = response?.item
      const idKey = String(variables?.id || item?.id || '')
      if (idKey && item) {
        setUserEditsById((prev) => ({
          ...prev,
          [idKey]: {
            fields: {
              ...(prev[idKey]?.fields || {}),
              entity_kind: item.entity_kind,
              prematch_entity_id: item.prematch_entity_id,
              prematch_label: item.prematch_label,
              matching_status: item.matching_status,
            },
          },
        }))
      }
    },
    onError: (err) => setNotice(`Übernahme Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`),
  })


  const enrichMutation = useMutation({
    mutationFn: () => {
      if (!runId) throw new Error('run_id_required')
      return emailStageApi.enrichAttachments({ run_id: runId, limit: 500 })
    },
    onSuccess: (data) => {
      setNotice(`Enrichment fertig: ${data.processed} verarbeitet, ${data.failed} Fehler, ${data.remaining} offen`)
      invalidateRunLiveQueries()
      qc.invalidateQueries({ queryKey: ['email-stage-kpis'] })
    },
    onError: (err) => setNotice(`Enrichment Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`),
  })

  const analyzeAttachmentMutation = useMutation({
    mutationFn: ({ attachmentId, force = false, forceVision = false }) =>
      emailStageApi.analyzeAttachment(attachmentId, { force, force_vision: forceVision }),
    onMutate: ({ attachmentId }) => {
      setActiveAnalyzeAttachmentId(String(attachmentId))
    },
    onSuccess: (data) => {
      const missing = (data?.required_missing || []).filter(Boolean)
      const flags = (data?.validation_flags || []).filter(Boolean)
      const detail = [
        `OCR=${data?.ocr_status || 'n/a'}`,
        `Typ=${data?.classification_hint || 'n/a'}`,
        `Conf=${typeof data?.confidence === 'number' ? data.confidence.toFixed(2) : 'n/a'}`,
        missing.length ? `fehlend:${missing.join(',')}` : null,
        flags.length ? `flags:${flags.join(',')}` : null,
      ]
        .filter(Boolean)
        .join(' | ')
      setNotice(`Analyse aktualisiert: ${detail}`)
      qc.invalidateQueries({ queryKey: ['email-stage-attachments', expandedId] })
      invalidateRunLiveQueries()
      qc.invalidateQueries({ queryKey: ['email-stage-research', expandedId] })
    },
    onError: (err) => {
      setNotice(`OCR/Analyse Fehler: ${formatApiDetail(err?.response?.data?.detail || err?.message || 'unbekannt')}`)
    },
    onSettled: () => {
      setActiveAnalyzeAttachmentId(null)
    },
  })

  const iaspExcludeMutation = useMutation({
    mutationFn: (itemId) => emailStageApi.iaspExclude(itemId),
    onSuccess: (_data, itemId) => {
      // Optimistic remove: same pattern as commit row dismissal.
      setDismissedStageIds((prev) => {
        const next = new Set(prev)
        next.add(String(itemId))
        return next
      })
      setSelectedIds((prev) => {
        const next = new Set(prev)
        next.delete(String(itemId))
        return next
      })
      setNotice('Mail als IASP ausgeschlossen und aus Stage entfernt.')
      invalidateRunLiveQueries()
    },
    onError: (err) => {
      setNotice(`IASP-Ausschluss Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`)
    },
  })

  const iaspExcludeBatchMutation = useMutation({
    mutationFn: (itemIds) => emailStageApi.iaspExcludeBatch(itemIds),
    onSuccess: (data, itemIds) => {
      setDismissedStageIds((prev) => {
        const next = new Set(prev)
        for (const id of itemIds) next.add(String(id))
        return next
      })
      setIaspMarkedIds((prev) => {
        const next = new Set(prev)
        for (const id of itemIds) next.delete(String(id))
        return next
      })
      setSelectedIds((prev) => {
        const next = new Set(prev)
        for (const id of itemIds) next.delete(String(id))
        return next
      })
      setNotice(`${data.excluded_count} IASP-Mail(s) ausgeschlossen und aus Stage entfernt.`)
      invalidateRunLiveQueries()
    },
    onError: (err) => {
      setNotice(`IASP-Batch-Ausschluss Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`)
    },
  })

  const splitAttachmentPagesMutation = useMutation({
    mutationFn: ({ attachmentId, documentTypeCode }) =>
      emailStageApi.splitAttachmentPages(attachmentId, { document_type_code: documentTypeCode || null }),
    onSuccess: (data, { itemId }) => {
      setNotice(`PDF aufgeteilt: ${data.pages_created} Seite(n) erstellt`)
      qc.invalidateQueries({ queryKey: ['email-stage-attachments', itemId] })
      invalidateRunLiveQueries()
    },
    onError: (err) => {
      const detail = err?.response?.data?.detail || err?.message || 'unbekannt'
      setNotice(`PDF-Split Fehler: ${detail === 'pdf_is_single_page' ? 'PDF hat nur eine Seite' : detail}`)
    },
  })

  const bulkReclassificationMutation = useMutation({
    mutationFn: () => emailStageApi.runReclassification({ limit: 300, only_staged: true }),
    onSuccess: (data) => {
      setNotice(`Bulk-Reklassifizierung: ${data.processed} verarbeitet, ${data.failed} Fehler, ${data.remaining} offen`)
      invalidateRunLiveQueries()
      qc.invalidateQueries({ queryKey: ['email-stage-attachments'] })
      qc.invalidateQueries({ queryKey: ['email-stage-kpis'] })
    },
    onError: (err) => setNotice(`Bulk-Reklassifizierung Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`),
  })

  const softResetMutation = useMutation({
    mutationFn: () => emailStageApi.resetSoft({ include_archived: true, requeue_ocr_failed: true }),
    onSuccess: (data) => {
      setNotice(
        `Soft-Reset: ${data.reset_items} Items zurückgesetzt, ${data.requeued_attachments} OCR requeued, ${data.broken_attachments} broken`,
      )
      invalidateRunLiveQueries()
      qc.invalidateQueries({ queryKey: ['email-stage-attachments'] })
      qc.invalidateQueries({ queryKey: ['email-stage-archive'] })
      qc.invalidateQueries({ queryKey: ['email-stage-tracking'] })
    },
    onError: (err) => setNotice(`Soft-Reset Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`),
  })

  const repairMissingMutation = useMutation({
    mutationFn: () => emailStageApi.repairMissingAttachments({ limit: 400 }),
    onSuccess: (data) => {
      setNotice(
        `Repair: ${data.repaired}/${data.checked} Einträge repariert, ${data.failed_items} Item-Fehler, ${data.failed_attachment_downloads} Attachment-Download-Fehler`,
      )
      invalidateRunLiveQueries()
      qc.invalidateQueries({ queryKey: ['email-stage-attachments'] })
      qc.invalidateQueries({ queryKey: ['email-stage-queue-stats'] })
    },
    onError: (err) => setNotice(`Repair Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`),
  })

  const upsertAttachmentInvoiceMutation = useMutation({
    mutationFn: ({ attachmentId, payload }) => emailStageApi.upsertAttachmentInvoice(attachmentId, payload),
    onSuccess: () => {
      setNotice('Rechnungsdaten übernommen.')
      qc.invalidateQueries({ queryKey: ['email-stage-research', expandedId] })
      qc.invalidateQueries({ queryKey: ['email-stage-attachments', expandedId] })
    },
    onError: (err) => {
      const detail = err?.response?.data?.detail
      if (detail?.code === 'invoice_validation_error' && detail?.fields) {
        const fieldText = Object.entries(detail.fields)
          .map(([k, v]) => `${k}: ${v}`)
          .join(' | ')
        setNotice(`Rechnungsformular Validierung: ${fieldText}`)
        return
      }
      setNotice(`Rechnungsformular Fehler: ${detail || err?.message || 'unbekannt'}`)
    },
  })
  const upsertAttachmentInvoiceAttachmentMutation = useMutation({
    mutationFn: ({ attachmentId, payload }) => emailStageApi.upsertAttachmentInvoiceAttachment(attachmentId, payload),
    onSuccess: () => {
      setNotice('Rechnungsanhang-Daten übernommen.')
      qc.invalidateQueries({ queryKey: ['email-stage-attachments', expandedId] })
    },
    onError: (err) => {
      setNotice(`Rechnungsanhang Fehler: ${formatApiDetail(err?.response?.data?.detail || err?.message || 'unbekannt')}`)
    },
  })
  const upsertAttachmentOrderMutation = useMutation({
    mutationFn: ({ attachmentId, payload }) => emailStageApi.upsertAttachmentOrder(attachmentId, payload),
    onSuccess: () => {
      setNotice('Bestelldaten übernommen.')
      qc.invalidateQueries({ queryKey: ['email-stage-research', expandedId] })
      qc.invalidateQueries({ queryKey: ['email-stage-attachments', expandedId] })
    },
    onError: (err) => {
      setNotice(`Bestellformular Fehler: ${formatApiDetail(err?.response?.data?.detail || err?.message || 'unbekannt')}`)
    },
  })
  const upsertAttachmentContractMutation = useMutation({
    mutationFn: ({ attachmentId, payload }) => emailStageApi.upsertAttachmentContract(attachmentId, payload),
    onSuccess: () => {
      setNotice('Vertragsdaten übernommen.')
      qc.invalidateQueries({ queryKey: ['email-stage-research', expandedId] })
      qc.invalidateQueries({ queryKey: ['email-stage-attachments', expandedId] })
    },
    onError: (err) => {
      setNotice(`Vertragsformular Fehler: ${formatApiDetail(err?.response?.data?.detail || err?.message || 'unbekannt')}`)
    },
  })
  const patchAttachmentMutation = useMutation({
    mutationFn: ({ attachmentId, payload }) => emailStageApi.patchAttachment(attachmentId, payload),
    onSuccess: () => {
      setInvoiceForm(null)
      setInvoiceAttachmentForm(null)
      // documentForm: do NOT clear unconditionally — the sync useEffect will
      // rebuild it only when the formKey genuinely changes (attachment or doc-type
      // family swap).  Clearing here caused the form to close on every entity_kind
      // or matching-data patch, making it impossible to change matching while the
      // form was open.
      qc.invalidateQueries({ queryKey: ['email-stage-attachments', expandedId] })
      qc.invalidateQueries({ queryKey: ['email-stage-classification-bundle', expandedId] })
      invalidateRunLiveQueries()
      if (expandedId) {
        qc.invalidateQueries({ queryKey: ['email-stage-item-hydration', expandedId] })
      }
    },
    onError: (err) => {
      setNotice(`Attachment-Update Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`)
    },
  })

  const spreadsheetPreviewQuery = useQuery({
    queryKey: ['mail-stage-spreadsheet-preview', selectedAttachment?.id],
    enabled: Boolean(selectedAttachment?.id && isSpreadsheetAttachment(selectedAttachment)),
    queryFn: () => emailStageApi.spreadsheetPreview(selectedAttachment.id),
    staleTime: 30_000,
    retry: 1,
  })

  const downloadAttachmentMutation = useMutation({
    mutationFn: async ({ id, filename, params = {} }) => {
      try {
        await emailStageApi.downloadAttachmentFile(id, filename, params)
      } catch (err) {
        if (err?.response?.status === 401) {
          await authApi.refresh()
          await emailStageApi.downloadAttachmentFile(id, filename, params)
          return
        }
        throw err
      }
    },
    onError: (err) => {
      setNotice(`Download fehlgeschlagen: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`)
    },
  })

  useEffect(() => {
    if (!selectedAttachment) return undefined
    const onKeyDown = (event) => {
      if (event.key === 'Escape') setSelectedAttachment(null)
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [selectedAttachment])

  const runLiveLogData = runLiveLogQuery.data
  const runStatus = String(runQuery.data?.status || '')
  const items = useMemo(() => {
    if (!runId) return []
    const liveIndex = new Map()
    for (const live of (runLiveLogData?.items || [])) {
      if (live?.message_id) liveIndex.set(String(live.message_id), live)
    }
    const reconnectRows = (reconnectListQuery.data?.items || []).map((row) => {
      const idKey = String(row.id || '').trim()
      const userEdit = idKey ? userEditsById[idKey] : null
      if (!userEdit?.fields) return row
      const merged = { ...row }
      for (const key of USER_EDIT_FIELDS) {
        if (Object.prototype.hasOwnProperty.call(userEdit.fields, key)) {
          merged[key] = userEdit.fields[key]
        }
      }
      return merged
    })
    const reconnectByMessageId = new Map()
    for (const row of reconnectRows) {
      const messageKey = String(row.message_id || '').trim()
      if (messageKey) reconnectByMessageId.set(messageKey, row)
    }
    const liveMapped = (runLiveLogData?.items || [])
      .map((live) => {
        const idKey = String(live.stage_item_id || '').trim()
        const hydrated = hydratedById[idKey]
          || reconnectByMessageId.get(String(live.message_id || '').trim())
          || {}
        return mapLiveItemToStageRow(
          live,
          hydrated,
          idKey ? userEditsById[idKey] : null,
          idKey ? matchingSnapshotById[idKey] : null,
        )
      })
      .filter(Boolean)
    const mergedById = new Map()
    for (const row of reconnectRows) {
      const idKey = String(row.id || '').trim()
      if (idKey) mergedById.set(idKey, row)
    }
    for (const row of liveMapped) {
      const idKey = String(row.id || '').trim()
      if (!idKey) continue
      mergedById.set(idKey, mergeStageDbAndLive(mergedById.get(idKey), row))
    }
    const sourceRows = [...mergedById.values()]
    const visibleRows = sourceRows.filter((row) => {
      if (dismissedStageIds.has(String(row.id))) return false
      const liveMail = liveIndex.get(String(row.message_id || ''))
      return shouldShowStageRow(row, liveMail, runStatus)
    })
    for (const row of visibleRows) {
      const id = String(row.id || '').trim()
      if (!id || stageRowOrderRef.current.has(id)) continue
      stageRowOrderRef.current.set(id, stageRowOrderCounterRef.current++)
    }
    return sortRowsByPinnedOrder(visibleRows, stageRowOrderRef.current)
  }, [
    runId,
    runLiveLogData,
    reconnectListQuery.data?.items,
    hydratedById,
    userEditsById,
    matchingSnapshotById,
    dismissedStageIds,
    runStatus,
  ])

  useEffect(() => {
    if (!items.length) return
    setIaspMarkedIds((prev) => {
      const next = new Set(prev)
      let changed = false
      for (const row of items) {
        const id = String(row.id || '').trim()
        if (id && row.iasp_related && !next.has(id)) {
          next.add(id)
          changed = true
        }
      }
      return changed ? next : prev
    })
  }, [items])

  const stageAllRows = useMemo(() => {
    if (!items.length) return []
    let rows = items
    if (q.trim()) {
      const needle = q.trim().toLowerCase()
      rows = rows.filter((row) =>
        [row.subject, row.sender_name, row.sender_email, row.body_text, row.body_preview, row.prematch_label, row.source_folder_name]
          .some((val) => String(val || '').toLowerCase().includes(needle)),
      )
    }
    if (classificationType) {
      rows = rows.filter((row) => String(row.classification_type || '') === classificationType)
    }
    if (entityKind) {
      rows = rows.filter((row) => String(row.entity_kind || '') === entityKind)
    }
    if (sourceFolderId) {
      rows = rows.filter((row) => String(row.source_folder_id || '') === sourceFolderId)
    }
    return rows
  }, [items, q, classificationType, entityKind, sourceFolderId])

  useEffect(() => {
    if (!expandedId || runQuery.data?.status === 'running') return
    const row = stageAllRows.find((entry) => String(entry.id) === String(expandedId))
    if (!row || !rowHasAttachments(row)) return
    if (!attachmentsQuery.isSuccess || (attachmentsQuery.data || []).length) return
    let cancelled = false
    emailStageApi.repairMissingAttachments({ limit: 25 }).then(() => {
      if (!cancelled) {
        qc.invalidateQueries({ queryKey: ['email-stage-attachments', expandedId] })
      }
    }).catch(() => {})
    return () => {
      cancelled = true
    }
  }, [expandedId, attachmentsQuery.isSuccess, attachmentsQuery.data, runQuery.data?.status, stageAllRows, qc])

  // Client-side optical filters on the run-live list only.
  const stageRows = useMemo(() => {
    if (!stageAllRows.length) return []
    let rows = stageAllRows
    if (stageViewMode === 'ready') {
      rows = rows.filter(
        (row) => Boolean(row.is_ready_for_stage_list) && String(row.processing_state || '') !== 'committed',
      )
    }
    if (matchingStatus) {
      rows = rows.filter((row) => String(row.matching_status || '') === matchingStatus)
    }
    if (attachmentFilter === 'with') {
      rows = rows.filter((row) => rowHasAttachments(row))
    } else if (attachmentFilter === 'without') {
      rows = rows.filter((row) => !rowHasAttachments(row))
    }
    return rows
  }, [stageAllRows, stageViewMode, matchingStatus, attachmentFilter])
  const commitLocked = commitInFlight || Boolean(commitProgress?.open)

  const runSequentialCommit = useCallback(
    async (itemIds) => {
      if (commitInFlightRef.current) return
      const ids = [...itemIds].map(String).filter(Boolean)
      if (!ids.length) return
      commitInFlightRef.current = true
      setCommitInFlight(true)

      const subjectById = new Map()
      for (const row of stageAllRows) {
        const key = String(row.stage_item_id || row.id || '')
        if (key) subjectById.set(key, row.subject || row.sender_email || 'Mail')
      }

      setCommitProgress({
        open: true,
        total: ids.length,
        done: 0,
        failed: 0,
        duplicates: 0,
        items: ids.map((id) => ({
          stageItemId: id,
          subject: subjectById.get(id) || id,
          status: 'pending',
          message: '',
          existingInvoiceId: null,
        })),
      })

      let totalProcessed = 0
      let totalFailed = 0
      let totalDuplicates = 0
      const succeededIds = []

      for (let index = 0; index < ids.length; index += 1) {
        const id = ids[index]
        const row = stageAllRows.find((r) => String(r.stage_item_id || r.id || '') === id)
        setCommitProgress((prev) => {
          if (!prev) return prev
          return {
            ...prev,
            items: prev.items.map((item) =>
              item.stageItemId === id ? { ...item, status: 'running', message: '' } : item,
            ),
          }
        })

        try {
          if (row) {
            const payload = {
              classification_type: row.classification_type,
              entity_kind: row.entity_kind,
              prematch_entity_id: row.prematch_entity_id || null,
              prematch_label: row.prematch_label || null,
              matching_status: row.matching_status,
            }
            await emailStageApi.patchItem(id, payload)
          }
          const enrichmentsApproved = row ? !enrichmentsBlockCommit(row, approvedEnrichments) : true
          const data = await emailStageApi.commitBatch({
            item_ids: [id],
            batch_size: 1,
            enrichments_approved_by_item: { [id]: enrichmentsApproved },
          })
          const result =
            (data?.item_results || []).find((row) => String(row.stage_item_id) === id) ||
            data?.item_results?.[0]
          const status = String(result?.status || (data?.total_failed ? 'failed' : 'committed'))
          const message = result?.message ? String(result.message) : ''
          const existingInvoiceId = result?.existing_invoice_id ? String(result.existing_invoice_id) : null

          if (status === 'failed' && isStageItemMissingCommitError(message)) {
            totalProcessed += 1
            succeededIds.push(id)
            setCommitProgress((prev) => {
              if (!prev) return prev
              return {
                ...prev,
                done: index + 1,
                items: prev.items.map((item) =>
                  item.stageItemId === id
                    ? { ...item, status: 'duplicate_skipped', message: stageItemMissingCommitMessage() }
                    : item,
                ),
              }
            })
            continue
          }

          if (status === 'failed') {
            totalFailed += 1
          } else {
            totalProcessed += 1
            succeededIds.push(id)
            if (status === 'duplicate_skipped') totalDuplicates += 1
          }

          setCommitProgress((prev) => {
            if (!prev) return prev
            return {
              ...prev,
              done: index + 1,
              failed: totalFailed,
              duplicates: totalDuplicates,
              items: prev.items.map((item) =>
                item.stageItemId === id
                  ? { ...item, status, message, existingInvoiceId }
                  : item,
              ),
            }
          })
        } catch (err) {
          const detail = err?.response?.data?.detail
          const message =
            (detail && typeof detail === 'object' && detail.message) ||
            (typeof detail === 'string' ? detail : '') ||
            err?.message ||
            'unbekannt'
          if (isStageItemMissingCommitError(message)) {
            totalProcessed += 1
            succeededIds.push(id)
            setCommitProgress((prev) => {
              if (!prev) return prev
              return {
                ...prev,
                done: index + 1,
                items: prev.items.map((item) =>
                  item.stageItemId === id
                    ? { ...item, status: 'duplicate_skipped', message: stageItemMissingCommitMessage() }
                    : item,
                ),
              }
            })
            continue
          }
          totalFailed += 1
          setCommitProgress((prev) => {
            if (!prev) return prev
            return {
              ...prev,
              done: index + 1,
              failed: totalFailed,
              items: prev.items.map((item) =>
                item.stageItemId === id ? { ...item, status: 'failed', message: String(message) } : item,
              ),
            }
          })
        }
      }

      setCommitResult({
        total_requested: ids.length,
        total_processed: totalProcessed,
        total_failed: totalFailed,
        remaining: 0,
        duplicates: totalDuplicates,
      })
      setNotice(
        `Batch-Commit: ${totalProcessed}/${ids.length} verarbeitet, ${totalFailed} Fehler, ${totalDuplicates} Duplikate übersprungen`,
      )

      if (succeededIds.length) {
        setDismissedStageIds((prev) => {
          const next = new Set(prev)
          for (const sid of succeededIds) next.add(sid)
          return next
        })
        setSelectedIds((prev) => {
          const next = new Set(prev)
          for (const sid of succeededIds) next.delete(sid)
          return next
        })
        setUserEditsById((prev) => {
          if (!Object.keys(prev).length) return prev
          const next = { ...prev }
          for (const sid of succeededIds) delete next[sid]
          return next
        })
      }
      invalidateRunLiveQueries()
      invalidatePostCommitDomainQueries()
      qc.invalidateQueries({ queryKey: ['email-stage-archive'] })
      qc.invalidateQueries({ queryKey: ['email-stage-kpis'] })

      commitInFlightRef.current = false
      setCommitInFlight(false)
    },
    [invalidatePostCommitDomainQueries, invalidateRunLiveQueries, qc, setNotice, stageAllRows],
  )

  const closeCommitProgress = useCallback(() => {
    setCommitProgress(null)
    commitInFlightRef.current = false
    setCommitInFlight(false)
  }, [])

  const hasClientSideNarrowing = stageViewMode === 'ready' || Boolean(matchingStatus) || Boolean(attachmentFilter)
  const documentTypes = documentTypesQuery.data || []
  const documentTypesLoadError = documentTypesQuery.isError || (documentTypesQuery.isSuccess && documentTypes.length === 0)
  const classificationOptions = useMemo(() => {
    const byValue = new Map()
    for (const docType of documentTypes) {
      const value = String(docType.code || '').trim()
      if (!value || byValue.has(value)) continue
      byValue.set(value, {
        value,
        label: docType.label_de || value,
        allowed_entity_kinds: docType.allowed_entity_kinds || null,
      })
    }
    return [...byValue.values()]
  }, [documentTypes])

  function mailClassificationOptionsForRow(row) {
    const selected = resolveMailClassificationCodeForRow(row, documentTypes)
    const selectedLabel = row?.mail_matching_preview?.mail_classification_label
      || row?.matching_reasons?.mail_classification_label
      || null
    return buildMailClassificationSelectOptions(
      documentTypes,
      row?.entity_kind,
      selected,
      selectedLabel,
    )
  }

  function classificationLabelForCode(code, row) {
    const normalized = String(code || '').trim()
    if (!normalized) return '—'
    const mailLabel = mailClassificationLabel(documentTypes, normalized, row?.classification_label_de)
    if (mailLabel !== '—') return mailLabel
    const fromTypes = documentTypes.find((dt) => String(dt.code) === normalized)
    if (fromTypes?.label_de) return fromTypes.label_de
    if (normalized === String(row?.classification_type || '').trim() && row?.classification_label_de) {
      return row.classification_label_de
    }
    return '—'
  }

  function ensureClassificationOption(byValue, code, row) {
    const normalized = String(code || '').trim()
    if (!normalized || byValue.has(normalized)) return
    byValue.set(normalized, {
      value: normalized,
      label: classificationLabelForCode(normalized, row),
    })
  }

  function filterClassificationOptionsByEntityKind(options, entityKind) {
    const kind = String(entityKind || '').trim()
    if (!kind || kind === 'unknown') return options
    return options.filter((opt) => {
      const allowed = opt.allowed_entity_kinds
      if (!Array.isArray(allowed) || allowed.length === 0) return true
      return allowed.includes(kind)
    })
  }

  function listClassificationSelectOptionsForRow(row) {
    const byValue = new Map(classificationOptions.map((opt) => [String(opt.value), opt]))
    const rowValue = String(row.classification_type || '').trim()
    const displayValue = listClassificationSelectValue(row)
    ensureClassificationOption(byValue, rowValue, row)
    ensureClassificationOption(byValue, displayValue, row)
    let options = filterClassificationOptionsByEntityKind([...byValue.values()], row?.entity_kind)
    const hasSuClassification = SU_SCHEINE_DOC_CODES.has(rowValue) || rowValue === 'su_scheine'
    if (hasSuClassification || row.entity_kind === 'subunternehmer') {
      ensureClassificationOption(byValue, 'su_scheine', row)
      options = [...byValue.values()]
      const suOption = options.find((opt) => opt.value === 'su_scheine')
      const granularScheine = options.filter((opt) => SU_SCHEINE_DOC_CODES.has(opt.value))
      if (suOption && granularScheine.length > 0) {
        options = options.filter((opt) => !SU_SCHEINE_DOC_CODES.has(opt.value) || opt.value === 'su_scheine')
      }
    }
    return options
  }

  function documentClassificationSelectOptionsForRow(row) {
    const byValue = new Map(classificationOptions.map((opt) => [String(opt.value), opt]))
    ensureClassificationOption(byValue, row.classification_type, row)
    return filterClassificationOptionsByEntityKind([...byValue.values()], row?.entity_kind)
  }

  function listClassificationSelectValue(row) {
    const code = String(row.classification_type || '').trim()
    if (SU_SCHEINE_DOC_CODES.has(code)) {
      return 'su_scheine'
    }
    return code
  }

  function attachmentClassificationSelectValue(attachment, row) {
    const code = String(attachmentClassificationType(attachment, row, attachmentsQuery.data) || '').trim()
    if (SU_SCHEINE_DOC_CODES.has(code)) return code
    if (code === 'su_scheine') return 'other_proof'
    return code || 'other'
  }

  function attachmentClassificationSelectOptionsForRow(row, attachment) {
    // Use the storage-scoped + entity-filtered builder (same as Mailbox/Reclassify)
    // to ensure all valid attachment doc types are reachable for re-selection.
    const filtered = filterAttachmentClassificationDocumentTypes(documentTypes, row?.entity_kind)
    const byValue = new Map()
    for (const docType of filtered) {
      const value = String(docType.code || '').trim()
      if (!value || byValue.has(value)) continue
      byValue.set(value, {
        value,
        label: docType.label_de || value,
        allowed_entity_kinds: docType.allowed_entity_kinds || null,
      })
    }
    const attValue = attachmentClassificationSelectValue(attachment, row)
    ensureClassificationOption(byValue, attValue, row)
    let options = [...byValue.values()]
    if (row.entity_kind === 'subunternehmer' || SU_SCHEINE_DOC_CODES.has(attValue)) {
      options = options.filter((opt) => opt.value !== 'su_scheine')
    }
    return options.sort((a, b) => a.label.localeCompare(b.label, 'de'))
  }

  function entityChoicesForRow(row) {
    const entityKind = String(row?.entity_kind || 'unknown').trim()
    const choices = entityOptionsByKind[entityKind] || []
    const selectedId = String(row?.prematch_entity_id || '').trim()
    if (!selectedId) return choices
    if (choices.some((choice) => String(choice.id) === selectedId)) return choices
    const fallbackLabel = prematchDisplayLabel(row, entityOptionsByKind)
    return [{ id: selectedId, label: fallbackLabel }, ...choices]
  }

  function prematchFirmKind(entityKind) {
    const map = {
      kundenkontakt: 'kunde',
      lieferantenkontakt: 'lieferant',
      subunternehmerkontakt: 'subunternehmer',
      mandantkontakt: 'mandant',
      finanzamtkontakt: 'finanzamt',
    }
    return map[entityKind] || entityKind
  }

  function prematchFirmChoicesForRow(row) {
    const firmKind = prematchFirmKind(String(row?.entity_kind || 'unknown').trim())
    const choices = entityOptionsByKind[firmKind] || []
    const selectedId = String(row?.prematch_entity_id || '').trim()
    if (!selectedId) return choices
    if (choices.some((choice) => String(choice.id) === selectedId)) return choices
    const fallbackLabel = prematchDisplayLabel(row, entityOptionsByKind)
    return [{ id: selectedId, label: fallbackLabel }, ...choices]
  }

  function contactChoicesForRow(row) {
    const entityKind = String(row?.entity_kind || 'unknown').trim()
    const parentKind = prematchFirmKind(entityKind)
    const prematchId = String(row?.prematch_entity_id || '').trim()
    const selectedId = String(
      row?.mail_matching_preview?.prematch_contact_id
      || row?.matching_reasons?.prematch_contact_id
      || row?.matching_reasons?.mandant_contact_id
      || '',
    ).trim()
    let choices = []
    if (parentKind === 'subunternehmer') {
      choices = (contractorContactsQuery.data || [])
        .filter((cc) => !prematchId || String(cc.contractor_id) === prematchId)
        .map((cc) => ({
          id: cc.id,
          label: formatContactLabel(cc, `${contractorById.get(String(cc.contractor_id))?.contractor_name || ''}`.trim()),
        }))
    } else if (parentKind === 'kunde') {
      choices = customerContacts
        .filter((cc) => !prematchId || String(cc.customer_id) === prematchId)
        .map((cc) => ({
          id: cc.id,
          label: formatContactLabel(cc, formatCustomerLabel(customerById.get(String(cc.customer_id)))),
        }))
    } else if (parentKind === 'lieferant') {
      choices = supplierContacts
        .filter((sc) => !prematchId || String(sc.supplier_id) === prematchId)
        .map((sc) => ({
          id: sc.id,
          label: formatContactLabel(sc, formatSupplierLabel(supplierById.get(String(sc.supplier_id)))),
        }))
    } else if (parentKind === 'mandant') {
      choices = (mandantContactsQuery.data || [])
        .filter((mc) => !prematchId || String(mc.mandant_id) === prematchId)
        .map((mc) => ({
          id: mc.id,
          label: formatContactLabel(mc, mandants.find((m) => String(m.id) === String(mc.mandant_id))?.company_name || ''),
        }))
    } else if (parentKind === 'finanzamt') {
      const offices = finanzamtOfficesQuery.data || []
      const officeById = new Map(offices.map((o) => [String(o.id), o]))
      choices = (finanzamtContactsQuery.data || [])
        .filter((fc) => !prematchId || String(fc.finanzamt_id) === prematchId)
        .map((fc) => {
          const office = officeById.get(String(fc.finanzamt_id))
          const parent = String(office?.name || office?.company || '').trim()
          const person = `${fc.last_name || ''} ${fc.first_name || ''}`.trim()
          return {
            id: fc.id,
            label: person ? `${person}${parent ? ` (${parent})` : ''}` : (parent || String(fc.id)),
          }
        })
    } else if (parentKind === 'other_contact') {
      choices = (otherContactsQuery.data || []).map((oc) => ({
        id: oc.id,
        label: String(oc.contact_label || oc.firma || oc.email || oc.id),
      }))
    }
    if (selectedId && !choices.some((choice) => String(choice.id) === selectedId)) {
      const fallback = row?.mail_matching_preview?.prematch_contact_label
        || row?.matching_reasons?.prematch_contact_label
        || selectedId
      choices = [{ id: selectedId, label: fallback }, ...choices]
    }
    return choices
  }

  const contractors = contractorsQuery.data || []
  const customers = customersQuery.data || []
  const mandants = mandantsQuery.data || []
  const finanzamtOffices = finanzamtOfficesQuery.data || []
  const suppliers = suppliersQuery.data || []
  const customerContacts = customerContactsQuery.data || []
  const supplierContacts = supplierContactsQuery.data || []
  const customerById = useMemo(() => {
    const map = new Map()
    for (const c of customers) map.set(String(c.id), c)
    return map
  }, [customers])
  const supplierById = useMemo(() => {
    const map = new Map()
    for (const s of suppliers) map.set(String(s.id), s)
    return map
  }, [suppliers])
  const entityOptionsByKind = useMemo(() => {
    return {
      subunternehmer: contractors.map((c) => ({ id: c.id, label: `${c.contractor_name} ${c.contractor_first_name || ''}`.trim() })),
      kunde: customers.map((c) => ({ id: c.id, label: formatCustomerLabel(c) })),
      kundenkontakt: customerContacts.map((cc) => ({
        id: cc.id,
        label: formatContactLabel(cc, formatCustomerLabel(customerById.get(String(cc.customer_id)))),
      })),
      mandant: mandants.map((m) => ({ id: m.id, label: m.company_name })),
      finanzamt: finanzamtOffices.map((o) => ({ id: o.id, label: o.name || o.company || o.id })),
      finanzamtkontakt: (finanzamtContactsQuery.data || []).map((fc) => {
        const office = finanzamtOffices.find((o) => String(o.id) === String(fc.finanzamt_id))
        const person = `${fc.last_name || ''} ${fc.first_name || ''}`.trim()
        const parent = String(office?.name || office?.company || '').trim()
        return {
          id: fc.id,
          label: person ? `${person}${parent ? ` (${parent})` : ''}` : (parent || String(fc.id)),
        }
      }),
      lieferant: suppliers.map((s) => ({ id: s.id, label: formatSupplierLabel(s) })),
      lieferantenkontakt: supplierContacts.map((sc) => ({
        id: sc.id,
        label: formatContactLabel(sc, formatSupplierLabel(supplierById.get(String(sc.supplier_id)))),
      })),
      other_contact: (otherContactsQuery.data || []).map((oc) => ({
        id: oc.id,
        label: String(oc.contact_label || oc.firma || oc.email || oc.id),
      })),
      unknown: [],
    }
  }, [
    contractors,
    customers,
    mandants,
    finanzamtOffices,
    suppliers,
    customerContacts,
    supplierContacts,
    customerById,
    supplierById,
    finanzamtContactsQuery.data,
    otherContactsQuery.data,
  ])
  const contractorById = useMemo(() => {
    const map = new Map()
    for (const c of contractors) map.set(String(c.id), c)
    return map
  }, [contractors])

  const folderOptions = useMemo(() => {
    const map = new Map()
    for (const row of items) {
      if (row.source_folder_id && !map.has(row.source_folder_id)) {
        map.set(row.source_folder_id, row.source_folder_path || row.source_folder_name || row.source_folder_id)
      }
    }
    return [...map.entries()].map(([id, label]) => ({ id, label }))
  }, [items])

  const run = runQuery.data
  const runProgress = runProgressQuery.data
  const runLiveLog = runLiveLogQuery.data
  const queueStats = queueStatsQuery.data
  const cronState = cronStateQuery.data
  const kpis = kpiQuery.data
  const tracking = trackingQuery.data
  const timesheetConcept = timesheetConceptQuery.data
  const visibleIds = useMemo(
    () => stageRows.map((row) => row.id),
    [stageRows],
  )
  const selectedCount = useMemo(
    () => visibleIds.filter((id) => selectedIds.has(id)).length,
    [visibleIds, selectedIds],
  )
  const iaspMarkedCount = useMemo(
    () => visibleIds.filter((id) => iaspMarkedIds.has(id)).length,
    [visibleIds, iaspMarkedIds],
  )
  const allVisibleSelected = visibleIds.length > 0 && selectedCount === visibleIds.length
  const upsertPct = phaseProgressPercent(runProgress?.phases?.upsert)
  const ocrPct = phaseProgressPercent(runProgress?.phases?.ocr)
  const matchingPct = phaseProgressPercent(runProgress?.phases?.matching)
  const persistPct = phaseProgressPercent(runProgress?.phases?.persist)
  const liveItems = runLiveLog?.items || []
  const attachmentCounts = runProgress?.attachment_counts || {}
  const ocrQueued = Number(attachmentCounts?.queued || 0)
  const ocrProcessing = Number(attachmentCounts?.processing || 0)
  const ocrDone = Number(attachmentCounts?.done || 0)
  const ocrFailed = Number(attachmentCounts?.failed || 0)
  const ocrTotal = ocrQueued + ocrProcessing + ocrDone + ocrFailed
  const ocrQueuePct = ocrTotal > 0 ? Math.round(((ocrDone + ocrFailed) / ocrTotal) * 100) : 0
  const currentProcessingMessageId = String(runLiveLog?.currently_processing_message_id || '')
  const currentProcessingMessageIdShort = currentProcessingMessageId
    ? clip(currentProcessingMessageId, 25)
    : ''
  const currentProcessingItem = useMemo(() => {
    if (!currentProcessingMessageId) return null
    return items.find((row) => String(row.message_id || '') === currentProcessingMessageId) || null
  }, [items, currentProcessingMessageId])
  const liveMailByMessageId = useMemo(() => {
    const map = new Map()
    for (const mail of liveItems) {
      if (mail?.message_id) map.set(String(mail.message_id), mail)
    }
    return map
  }, [liveItems])


  const currentAttachment = useMemo(() => {
    if (!selectedAttachment) return null
    const match = (attachmentsQuery.data || []).find((a) => a.id === selectedAttachment.id)
    return match || selectedAttachment
  }, [selectedAttachment, attachmentsQuery.data])

  const expandedRow = useMemo(
    () => items.find((row) => String(row.id) === String(expandedId)) || null,
    [items, expandedId],
  )

  useEffect(() => {
    if (!expandedId || !selectedAttachment || !expandedRow) return
    const att = currentAttachment || selectedAttachment
    if (!att?.id) return
    const attType = effectiveAttachmentDocType(att, expandedRow, attachmentsQuery.data)
    const formKey = `${att.id}:${attType}`
    if (isRechnungsanhangContext(expandedRow, att, attachmentsQuery.data)) {
      setInvoiceForm(null)
      setDocumentForm(null)
      setInvoiceAttachmentForm((prev) => {
        if (prev?.formKey === formKey) return prev
        const prefill = att?.invoice_prefill || {}
        const currency = String(prefill.currency || 'EUR').toUpperCase()
        const lineItems = prefill.line_items
        return {
          attachmentId: att.id,
          formKey,
          currency,
          values: {
            invoice_nr: prefill.invoice_nr || '',
            bestellnummer: prefill.bestellnummer || '',
            projektnummer: prefill.projektnummer || '',
            kostenart: prefill.kostenart || '',
            value_net_euro: formatMoneyField(prefill.value_net_euro || '', currency),
            currency,
            line_items: lineItems ? JSON.stringify(lineItems, null, 2) : '',
            notes: prefill.notes || '',
            classification_status: 'not_finalized',
          },
        }
      })
      return
    }
    if (isFullInvoiceContext(expandedRow, att, attachmentsQuery.data)) {
      setInvoiceAttachmentForm(null)
      setDocumentForm(null)
      setInvoiceForm((prev) => {
        if (prev?.formKey === formKey) return prev
        const invoiceCurrency = String(att?.invoice_prefill?.currency || 'EUR').toUpperCase()
        const outgoing = isOutgoingInvoiceContext(expandedRow, att, attachmentsQuery.data)
        return {
          attachmentId: att.id,
          formKey,
          currency: invoiceCurrency,
          values: {
            sender_type:
              expandedRow?.entity_kind === 'lieferant'
                ? 'lieferant'
                : expandedRow?.entity_kind === 'mandant'
                  ? 'mandant'
                  : expandedRow?.entity_kind === 'kunde'
                    ? 'kunde'
                    : 'subunternehmer',
            sender_reference_id: expandedRow?.prematch_entity_id || '',
            invoice_type: outgoing ? 'outgoing' : 'incoming',
            paid_status: 'open',
            classification_status: 'not_finalized',
            currency: invoiceCurrency,
            invoice_nr: att?.invoice_prefill?.invoice_nr || '',
            invoice_date: att?.invoice_prefill?.invoice_date || '',
            tax_id: att?.invoice_prefill?.tax_id || '',
            value_net_euro: formatMoneyField(att?.invoice_prefill?.value_net_euro || '', invoiceCurrency),
            value_vat_percent: formatPercentField(att?.invoice_prefill?.value_vat_percent || ''),
            value_vat_euro: formatMoneyField(att?.invoice_prefill?.value_vat_euro || '', invoiceCurrency),
            value_gross_euro: formatMoneyField(
              att?.invoice_prefill?.value_gross_euro || att?.invoice_prefill?.value_euro || '',
              invoiceCurrency,
            ),
            tax_exchange: att?.invoice_prefill?.tax_exchange ?? false,
            sender_name: att?.invoice_prefill?.sender_name || '',
            sender_firstname: att?.invoice_prefill?.sender_firstname || '',
            sender_company: att?.invoice_prefill?.sender_company || '',
            sender_street: att?.invoice_prefill?.sender_street || '',
            sender_hausnr: att?.invoice_prefill?.sender_hausnr || '',
            sender_plz: att?.invoice_prefill?.sender_plz || '',
            sender_city: att?.invoice_prefill?.sender_city || '',
            sender_country: inferSenderCountry(att?.invoice_prefill || {}, expandedRow),
            sender_email: att?.invoice_prefill?.sender_email || '',
            recipient_name: att?.invoice_prefill?.recipient_name || '',
            recipient_firstname: att?.invoice_prefill?.recipient_firstname || '',
            recipient_company: att?.invoice_prefill?.recipient_company || '',
            recipient_street: att?.invoice_prefill?.recipient_street || '',
            recipient_hausnr: att?.invoice_prefill?.recipient_hausnr || '',
            recipient_city: att?.invoice_prefill?.recipient_city || '',
            recipient_plz: att?.invoice_prefill?.recipient_plz || '',
            recipient_country: att?.invoice_prefill?.recipient_country || 'Deutschland',
          },
        }
      })
      return
    }
    setInvoiceForm(null)
    setInvoiceAttachmentForm(null)
    setDocumentForm((prev) => {
      if (prev?.formKey === formKey) return prev
      // Same attachment + same doc-type family (e.g. stundenzettel ↔ subcontractor_timesheet):
      // preserve form content so that changing entity_kind / prematch_entity_id
      // does not wipe user-entered data.
      if (
        prev?.attachmentId === att.id &&
        TIMESHEET_DOC_CODES.has(prev?.docTypeCode) &&
        TIMESHEET_DOC_CODES.has(attType)
      ) {
        return { ...prev, formKey, docTypeCode: attType }
      }
      const module = resolveDocumentFormModule(attType)
      return {
        rowId: expandedRow.id,
        attachmentId: att.id,
        formKey,
        docTypeCode: attType,
        values: buildDocumentFormValues(module, att),
      }
    })
  }, [
    expandedId,
    expandedRow?.id,
    expandedRow?.classification_type,
    expandedRow?.entity_kind,
    expandedRow?.prematch_entity_id,
    expandedRow?.direction,
    expandedRow?.matching_reasons?.mail_direction,
    selectedAttachment?.id,
    currentAttachment?.id,
    currentAttachment?.invoice_prefill,
    currentAttachment?.document_prefill,
    currentAttachment?.extracted_classification,
    attachmentsQuery.data,
  ])
  useEffect(() => {
    setBatchStatusSummary({
      runStatus: run?.status || 'idle',
      runId: run?.id || runId || '—',
      mailsRead: runLiveLog?.mails_read || 0,
      withAttachments: runProgress?.counters?.messages_with_attachments || 0,
      currentMessageId: currentProcessingMessageIdShort || '—',
    })
  }, [
    setBatchStatusSummary,
    run?.status,
    run?.id,
    runId,
    runLiveLog?.mails_read,
    runProgress?.counters?.messages_with_attachments,
    currentProcessingMessageIdShort,
  ])

  useEffect(() => {
    // No UI-click-driven auto-analysis; backend enrichment queue is authoritative.
  }, [])

  function openCreateForm(row, action, suggestion = {}, research = null) {
    const senderEmail = suggestion.sender_email || row.sender_email || ''
    const fallbackName = row.sender_name || row.prematch_label || ''
    const parsed = parseContactNameFields({
      senderName: fallbackName,
      senderEmail,
      suggestionFirst: suggestion.sender_firstname,
      suggestionLast: suggestion.sender_name,
    })
    const firstName = parsed.firstName
    const lastName = parsed.lastName
    const bestCustomerHit = research?.best?.kunde?.[0]
    const bestSupplierHit = research?.best?.lieferant?.[0]
    let customerId = resolveIdentityCustomerId(row)
    if (!customerId && (row.entity_kind === 'kunde' || row.entity_kind === 'mandant')) {
      customerId = row.prematch_entity_id || ''
    } else if (!customerId && row.entity_kind === 'kundenkontakt' && row.prematch_entity_id) {
      const linked = customerContacts.find((cc) => String(cc.id) === String(row.prematch_entity_id))
      customerId = linked?.customer_id || ''
    } else if (!customerId && bestCustomerHit?.entity_id) {
      customerId = bestCustomerHit.entity_id
    }
    let supplierId = ''
    if (row.entity_kind === 'lieferant') {
      supplierId = row.prematch_entity_id || ''
    } else if (row.entity_kind === 'lieferantenkontakt' && row.prematch_entity_id) {
      const linked = supplierContacts.find((sc) => String(sc.id) === String(row.prematch_entity_id))
      supplierId = linked?.supplier_id || ''
    } else if (bestSupplierHit?.entity_id) {
      supplierId = bestSupplierHit.entity_id
    }
    let contractorId = ''
    if (row.entity_kind === 'subunternehmer') {
      contractorId = row.prematch_entity_id || ''
    }
    setCreateEntityForm({
      rowId: row.id,
      action,
      values: {
        contractor_first_name: firstName || '',
        contractor_name: lastName || fallbackName || '',
        sendercompany: suggestion.sender_company || '',
        senderstreet: suggestion.sender_street || '',
        senderhausnr: suggestion.sender_hausnr || '',
        senderplz: suggestion.sender_plz || '',
        sendercity: suggestion.sender_city || '',
        sendercountry: suggestion.sender_country || 'Deutschland',
        senderemail: suggestion.sender_email || row.sender_email || '',
        contractor_email_alt_1: '',
        contractor_email_alt_2: '',
        customer_id: customerId,
        supplier_id: supplierId,
        contractor_id: contractorId,
        first_name: firstName || '',
        last_name: lastName || '',
        phone: suggestion.sender_phone || '',
        position: '',
      },
    })
  }

  function submitCreateEntityForm() {
    if (!createEntityForm) return
    const row = items.find((it) => it.id === createEntityForm.rowId)
    if (!row) {
      setNotice('Übernahmeformular: Stage-Zeile nicht gefunden. Bitte Zeile erneut öffnen.')
      return
    }
    const v = createEntityForm.values
    if (createEntityForm.action === 'create_kundenkontakt') {
      const customerId = String(v.customer_id || row.prematch_entity_id || '').trim()
      const lastName = String(v.last_name || row.sender_name || '').trim()
      if (!customerId || !lastName) {
        setNotice('Für Kundenkontakt sind Kunde und Nachname erforderlich.')
        return
      }
      applyActionMutation.mutate({
        id: row.id,
        action_type: createEntityForm.action,
        payload: {
          customer_id: customerId,
          first_name: String(v.first_name || '').trim() || null,
          last_name: lastName,
          email: v.senderemail || row.sender_email || '',
          phone: String(v.phone || '').trim() || null,
          position: String(v.position || '').trim() || null,
        },
      })
    } else if (createEntityForm.action === 'create_lieferantenkontakt') {
      const supplierId = String(v.supplier_id || '').trim()
      const lastName = String(v.last_name || row.sender_name || '').trim()
      if (!supplierId || !lastName) {
        setNotice('Für Lieferantenkontakt sind Lieferant und Nachname erforderlich.')
        return
      }
      applyActionMutation.mutate({
        id: row.id,
        action_type: createEntityForm.action,
        payload: {
          supplier_id: supplierId,
          first_name: String(v.first_name || '').trim() || null,
          last_name: lastName,
          email: v.senderemail || row.sender_email || '',
          phone: String(v.phone || '').trim() || null,
          position: String(v.position || '').trim() || null,
        },
      })
    } else if (createEntityForm.action === 'create_subunternehmerkontakt') {
      const contractorId = String(v.contractor_id || row.prematch_entity_id || '').trim()
      const lastName = String(v.last_name || row.sender_name || '').trim()
      if (!contractorId || !lastName) {
        setNotice('Für Subunternehmer-Kontakt sind Subunternehmer und Nachname erforderlich.')
        return
      }
      applyActionMutation.mutate({
        id: row.id,
        action_type: createEntityForm.action,
        payload: {
          contractor_id: contractorId,
          first_name: String(v.first_name || '').trim() || null,
          last_name: lastName,
          email: v.senderemail || row.sender_email || '',
          phone: String(v.phone || '').trim() || null,
          position: String(v.position || '').trim() || null,
        },
      })
    } else {
      applyActionMutation.mutate({
        id: row.id,
        action_type: createEntityForm.action,
        payload: {
          entity_id: row.prematch_entity_id,
          entity_kind: row.entity_kind,
          label: row.prematch_label,
          contractor_name: v.contractor_name || row.sender_name || 'Unbekannt',
          contractor_first_name: v.contractor_first_name || '',
          contractor_company: v.sendercompany || v.contractor_company || '',
          contractor_email: v.senderemail || row.sender_email || '',
          contractor_email_alt_1: String(v.contractor_email_alt_1 || '').trim() || null,
          contractor_email_alt_2: String(v.contractor_email_alt_2 || '').trim() || null,
          contractor_street: v.senderstreet || '',
          contractor_house_number: v.senderhausnr || '',
          contractor_postal_code: v.senderplz || '',
          contractor_city: v.sendercity || '',
          contractor_country: v.sendercountry || 'Deutschland',
          company_name: v.sendercompany || row.sender_name || 'Neue Firma',
          name: v.sendercompany || row.sender_name || 'Neuer Lieferant',
          email: v.senderemail || row.sender_email || '',
        },
      })
    }
    setCreateEntityForm(null)
  }

  function startInvoiceForm(row, attachment, suggestion = {}) {
    const senderType =
      row?.entity_kind === 'lieferant'
        ? 'lieferant'
        : row?.entity_kind === 'mandant'
          ? 'mandant'
          : row?.entity_kind === 'kunde'
          ? 'kunde'
          : 'subunternehmer'
    const invoiceCurrency = String(suggestion.currency || 'EUR').toUpperCase()
    const outgoing = isOutgoingInvoiceContext(row, attachment, attachmentsQuery.data)
    const attType = effectiveAttachmentDocType(attachment, row, attachmentsQuery.data)
    setInvoiceAttachmentForm(null)
    setInvoiceForm({
      attachmentId: attachment.id,
      formKey: `${attachment.id}:${attType}`,
      currency: invoiceCurrency,
      values: {
        sender_type: senderType,
        sender_reference_id: row?.prematch_entity_id || '',
        invoice_type: suggestion.invoice_type || (outgoing ? 'outgoing' : 'incoming'),
        paid_status: 'open',
        classification_status: 'not_finalized',
        currency: invoiceCurrency,
        invoice_nr: suggestion.invoice_nr || '',
        invoice_date: suggestion.invoice_date || '',
        tax_id: suggestion.tax_id || '',
        value_net_euro: formatMoneyField(suggestion.value_net_euro || '', invoiceCurrency),
        value_vat_percent: formatPercentField(suggestion.value_vat_percent || ''),
        value_vat_euro: formatMoneyField(suggestion.value_vat_euro || '', invoiceCurrency),
        value_gross_euro: formatMoneyField(
          suggestion.value_gross_euro || suggestion.value_euro || '',
          invoiceCurrency,
        ),
        tax_exchange: suggestion.tax_exchange ?? false,
        sender_name: suggestion.sender_name || '',
        sender_firstname: suggestion.sender_firstname || '',
        sender_company: suggestion.sender_company || '',
        sender_street: suggestion.sender_street || '',
        sender_hausnr: suggestion.sender_hausnr || '',
        sender_plz: suggestion.sender_plz || '',
        sender_city: suggestion.sender_city || '',
        sender_country: inferSenderCountry(suggestion, row),
        sender_email: suggestion.sender_email || '',
        recipient_name: suggestion.recipient_name || '',
        recipient_firstname: suggestion.recipient_firstname || '',
        recipient_company: suggestion.recipient_company || '',
        recipient_street: suggestion.recipient_street || '',
        recipient_hausnr: suggestion.recipient_hausnr || '',
        recipient_city: suggestion.recipient_city || '',
        recipient_plz: suggestion.recipient_plz || '',
        recipient_country: suggestion.recipient_country || 'Deutschland',
      },
    })
  }

  function startInvoiceAttachmentForm(row, attachment, suggestion = {}) {
    const currency = String(suggestion.currency || 'EUR').toUpperCase()
    const lineItems = suggestion.line_items
    setInvoiceForm(null)
    setInvoiceAttachmentForm({
      attachmentId: attachment.id,
      formKey: `${attachment.id}:invoice_attachment`,
      currency,
      values: {
        invoice_nr: suggestion.invoice_nr || '',
        bestellnummer: suggestion.bestellnummer || '',
        projektnummer: suggestion.projektnummer || '',
        kostenart: suggestion.kostenart || '',
        value_net_euro: formatMoneyField(suggestion.value_net_euro || '', currency),
        currency,
        line_items: lineItems ? JSON.stringify(lineItems, null, 2) : '',
        notes: suggestion.notes || '',
        classification_status: 'not_finalized',
      },
    })
  }

  function submitInvoiceAttachmentForm(options = {}) {
    if (!invoiceAttachmentForm) return
    const mode = options.mode || 'save'
    const payload = {
      ...invoiceAttachmentForm.values,
      classification_status: mode === 'finalize' ? 'finalized' : invoiceAttachmentForm.values.classification_status || 'not_finalized',
    }
    if ('value_net_euro' in payload) {
      payload.value_net_euro = canonicalMoneyField(payload.value_net_euro)
    }
    if (payload.line_items) {
      try {
        payload.line_items = JSON.parse(String(payload.line_items))
      } catch {
        setNotice('Positionen: ungültiges JSON')
        return
      }
    } else {
      payload.line_items = null
    }
    upsertAttachmentInvoiceAttachmentMutation.mutate({
      attachmentId: invoiceAttachmentForm.attachmentId,
      payload,
    })
  }

  function submitInvoiceForm(options = {}) {
    if (!invoiceForm) return
    const mode = options.mode || 'save'
    const payload = {
      ...invoiceForm.values,
      classification_status: mode === 'finalize' ? 'finalized' : invoiceForm.values.classification_status || 'not_finalized',
    }
    for (const key of MONEY_FIELDS) {
      if (key in payload) payload[key] = canonicalMoneyField(payload[key])
    }
    for (const key of PERCENT_FIELDS) {
      if (key in payload) payload[key] = canonicalPercentField(payload[key])
    }
    if (mode === 'finalize') {
      const missing = FINALIZE_REQUIRED_FIELDS.filter((k) => !String(payload[k] ?? '').trim())
      if (missing.length) {
        setNotice(`Finalize blockiert (fehlend): ${missing.join(', ')}`)
        return
      }
    }
    upsertAttachmentInvoiceMutation.mutate({
      attachmentId: invoiceForm.attachmentId,
      payload,
    })
  }

  function startDocumentForm(row, attachment) {
    const docTypeCode = attachmentClassificationSelectValue(attachment, row)
    const module = resolveDocumentFormModule(docTypeCode)
    // Restore an in-progress draft for this attachment if one exists (prevents
    // data loss when switching between split pages / attachments).
    const draft = documentDraftsByAttachmentId[attachment.id]
    setDocumentForm({
      rowId: row.id,
      attachmentId: attachment.id,
      docTypeCode,
      values: draft?.values ? { ...draft.values } : buildDocumentFormValues(module, attachment),
    })
  }

  function updateDocumentFormValue(key, value) {
    setDocumentForm((prev) => {
      if (!prev) return prev
      const next = { ...prev, values: { ...prev.values, [key]: value } }
      setDocumentDraftsByAttachmentId((drafts) => ({
        ...drafts,
        [prev.attachmentId]: { rowId: prev.rowId, docTypeCode: prev.docTypeCode, values: next.values },
      }))
      return next
    })
  }

  function submitDocumentForm() {
    if (!documentForm) return
    const row = items.find((it) => it.id === documentForm.rowId)
    if (!row) return
    if (String(documentForm.docTypeCode || '') === 'purchase_order') {
      // Bestellung uses its own metadata store (order_meta_manual) so the order
      // preview/commit pick up the edits.
      upsertAttachmentOrderMutation.mutate({
        attachmentId: documentForm.attachmentId,
        payload: { ...documentForm.values },
      })
    } else if (CONTRACT_DOC_CODES.has(String(documentForm.docTypeCode || ''))) {
      // Contracts use their own metadata store (contract_meta_manual).
      upsertAttachmentContractMutation.mutate({
        attachmentId: documentForm.attachmentId,
        payload: { ...documentForm.values, document_type_code: documentForm.docTypeCode },
      })
    } else {
      applyActionMutation.mutate({
        id: row.id,
        action_type: 'upsert_document_metadata',
        payload: {
          attachment_id: documentForm.attachmentId,
          ...documentForm.values,
        },
      })
    }
    // Clear the persisted draft once it is saved.
    setDocumentDraftsByAttachmentId((drafts) => {
      const next = { ...drafts }
      delete next[documentForm.attachmentId]
      return next
    })
    setNotice('Dokument-Metadaten gespeichert.')
  }

  function closeClassificationEditor() {
    setInvoiceAttachmentForm(null)
    setInvoiceForm(null)
    setDocumentForm(null)
    setSelectedAttachment(null)
  }

  async function openClassificationEditor(row, attachment) {
    let freshAttachment = attachment
    try {
      const needsForcedAnalyze = isFullInvoiceContext(row, attachment, attachmentsQuery.data) && (
        attachment?.ocr_status !== 'done'
        || Number(attachment?.invoice_fillable_count || 0) < 8
      )
      if (needsForcedAnalyze) {
        await analyzeAttachmentMutation.mutateAsync({ attachmentId: attachment.id, force: true })
        const rows = await emailStageApi.listAttachments(row.id)
        const found = (rows || []).find((x) => x.id === attachment.id)
        if (found) freshAttachment = found
      }
    } catch (err) {
      setNotice(`OCR/Analyse Fehler: ${formatApiDetail(err?.response?.data?.detail || err?.message || 'unbekannt')}`)
    }

    setSelectedAttachment(freshAttachment)
    if (isRechnungsanhangContext(row, freshAttachment, attachmentsQuery.data)) {
      setDocumentForm(null)
      startInvoiceAttachmentForm(row, freshAttachment, { ...(freshAttachment?.invoice_prefill || {}) })
    } else if (isFullInvoiceContext(row, freshAttachment, attachmentsQuery.data)) {
      setDocumentForm(null)
      startInvoiceForm(row, freshAttachment, { ...(freshAttachment?.invoice_prefill || {}) })
    } else {
      setInvoiceForm(null)
      setInvoiceAttachmentForm(null)
      startDocumentForm(row, freshAttachment)
    }
  }

  return (
    <div className="-mx-4 flex w-[calc(100%+2rem)] flex-col gap-6 px-4 md:-mx-8 md:w-[calc(100%+4rem)] md:px-8">
      <header>
        <p className="text-xs uppercase tracking-[0.32em] text-text-muted">Import / Inbox</p>
        <h1 className="mt-2 font-display text-3xl tracking-[0.16em] uppercase">
          E-Mail-Import Stage 1
        </h1>
        <p className="sr-only" aria-label={UI_REVISION}>{UI_REVISION}</p>
        <p className="mt-2 text-sm text-text-muted">
          Vollständige Stage-Erfassung mit Run-Status, Reconciliation und Attachment-Viewer.
        </p>
      </header>

      {batchStatusOpen && (
        <aside className="fixed right-4 top-24 z-40 h-[calc(100vh-7rem)] w-[28vw] min-w-[320px] max-w-[520px] overflow-y-auto rounded border border-border-glow/50 bg-bg-base/95 p-3 shadow-2xl">
          {run && (
            <div className="mt-1 grid gap-2 rounded border border-border-glow/40 bg-bg-base/30 p-3 text-xs text-text-muted md:grid-cols-1">
              <p>Status: <span className="text-text-primary">{run.status}</span></p>
              <p>Gesehen: <span className="text-text-primary">{run.total_messages_seen}</span></p>
              <p>Mit Anhang: <span className="text-text-primary">{run.total_messages_with_attachments}</span></p>
              <p>Verbleibend (Schätzung): <span className="text-text-primary">{Math.max(0, run.total_messages_with_attachments - run.total_inserted - run.total_already_present)}</span></p>
              <p>Neu: <span className="text-success">{run.total_inserted}</span></p>
              <p>Bereits da: <span className="text-text-primary">{run.total_already_present}</span></p>
              <p>Fehler: <span className="text-warning">{run.total_failed}</span></p>
              <p>Ordner verarbeitet: <span className="text-text-primary">{run.processed_folders}/{run.total_folders}</span></p>
              <p>Run ID: <span className="break-all text-text-primary">{run.id}</span></p>
              {run.last_error && (
                <p className="text-warning">Letzter Fehler: {run.last_error}</p>
              )}
            </div>
          )}
          {runProgress && (
            <div className="mt-3 rounded border border-border-glow/40 bg-bg-base/20 p-3 text-xs text-text-muted">
              <p>
                Async-Phase: <span className="text-text-primary">{runProgress.current_phase}</span>
              </p>
              <p>
                Reason: <span className={runProgress.is_stale ? 'text-warning' : 'text-text-primary'}>{runProgress.phase_reason || '—'}</span>
                {' '}| Last Progress: <span className="text-text-primary">{runProgress.last_progress_at || '—'}</span>
                {' '}| Stale: <span className={runProgress.is_stale ? 'text-warning' : 'text-text-primary'}>{runProgress.is_stale ? `ja (${runProgress.stale_for_seconds}s)` : 'nein'}</span>
              </p>
              <p>
                Upsert: <span className="text-text-primary">{runProgress.phases?.upsert?.processed || 0}/{runProgress.phases?.upsert?.total || 0}</span> | OCR:{' '}
                <span className="text-text-primary">{runProgress.phases?.ocr?.processed || 0}/{runProgress.phases?.ocr?.total || 0}</span> | Matching:{' '}
                <span className="text-text-primary">{runProgress.phases?.matching?.processed || 0}/{runProgress.phases?.matching?.total || 0}</span> | Persisted:{' '}
                <span className="text-text-primary">{runProgress.phases?.persist?.processed || 0}/{runProgress.phases?.persist?.total || 0}</span>
              </p>
              <p>
                Reconstruction Gate:{' '}
                <span className={runProgress.reconstruction_gate?.consistency_status === 'ok' ? 'text-success' : 'text-warning'}>
                  {runProgress.reconstruction_gate?.consistency_status || 'n/a'}
                </span>
                {' '}| decision_mode:{' '}
                <span className="text-text-primary">{runProgress.reconstruction_gate?.decision_mode || 'linear_reclass_cache'}</span>
                {' '}| missing_features:{' '}
                <span className="text-text-primary">{runProgress.reconstruction_gate?.missing_features_count || 0}</span>
                {' '}| unresolved_matching:{' '}
                <span className="text-text-primary">{runProgress.reconstruction_gate?.unresolved_matching_count || 0}</span>
              </p>
              <p>
                Mails gelesen: <span className="text-text-primary">{runProgress.counters?.messages_seen || 0}</span> | Mit Anhängen:{' '}
                <span className="text-text-primary">{runProgress.counters?.messages_with_attachments || 0}</span> | Bereits vorhanden:{' '}
                <span className="text-text-primary">{runProgress.counters?.already_present || 0}</span> | Neu:{' '}
                <span className="text-text-primary">{runProgress.counters?.inserted || 0}</span>
              </p>
              <div className="mt-2 space-y-2">
                {[
                  ['Upsert', upsertPct],
                  ['OCR', ocrPct],
                  ['Matching', matchingPct],
                  ['Persist', persistPct],
                ].map(([label, pct]) => (
                  <div key={label}>
                    <p className="text-[10px] text-text-muted">{label}: <span className="text-text-primary">{pct}%</span></p>
                    <div className="h-2 w-full rounded bg-bg-base/50">
                      <div className="h-2 rounded bg-accent-soft transition-all duration-500" style={{ width: `${pct}%` }} />
                    </div>
                  </div>
                ))}
              </div>
              <div className="mt-3 rounded border border-border-glow/30 bg-bg-base/20 p-2">
                <p className="text-[11px] uppercase tracking-[0.16em] text-text-primary">OCR-Queue (Batch)</p>
                <p className="mt-1 text-[11px]">
                  queued: <span className="text-text-primary">{ocrQueued}</span> | processing:{' '}
                  <span className="text-warning">{ocrProcessing}</span> | done:{' '}
                  <span className="text-success">{ocrDone}</span> | failed:{' '}
                  <span className="text-warning">{ocrFailed}</span> | total:{' '}
                  <span className="text-text-primary">{ocrTotal}</span>
                </p>
                <div className="mt-1 h-2 w-full rounded bg-bg-base/60">
                  <div className="h-2 rounded bg-accent-soft transition-all duration-500" style={{ width: `${ocrQueuePct}%` }} />
                </div>
                <p className="mt-1 text-[11px] text-text-muted">Queue-Fortschritt: <span className="text-text-primary">{ocrQueuePct}%</span></p>
                <p className="mt-1 text-[11px]">
                  Aktuelle Message: <span className="text-text-primary">{currentProcessingMessageIdShort || '—'}</span>
                </p>
                <p className="text-[11px]">
                  Zugeordnet zu: <span className="text-text-primary">{currentProcessingItem?.prematch_label || '—'}</span>{' '}
                  ({currentProcessingItem?.entity_kind || 'unknown'})
                </p>
              </div>
            </div>
          )}
          {runLiveLog && (
            <div className="mt-3 rounded border border-accent-soft/40 bg-accent-soft/10 p-3 text-xs text-text-muted">
              <p className="text-xs uppercase tracking-[0.18em] text-text-primary">Live-Erfassung / Reader-Log</p>
              <p className="mt-1">
                Gelesen: <span className="text-text-primary">{runLiveLog.mails_read || 0}</span> | First-Mail-Latenz:{' '}
                <span className="text-text-primary">{runLiveLog.first_mail_latency_ms ?? '—'} ms</span> | Read/s:{' '}
                <span className="text-text-primary">{runLiveLog.mails_per_second ?? 0}</span>
              </p>
              <div className="mt-2 max-h-[260px] overflow-y-auto space-y-2 pr-1">
                {liveItems.length === 0 && <p className="text-text-muted">Noch keine gelesenen Mails im Live-Log.</p>}
                {liveItems.map((mail) => {
                  const isActive = mail.message_id === runLiveLog.currently_processing_message_id
                  return (
                    <div
                      key={mail.message_id}
                      className={`rounded border p-2 ${isActive ? 'border-warning/70 bg-warning/10' : 'border-border-glow/30 bg-bg-base/20'}`}
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <p className="text-text-primary">
                          {mail.subject || '(ohne Betreff)'}{' '}
                          {isActive && <span className="rounded bg-warning/20 px-1.5 py-0.5 text-[10px] text-warning">Aktuell</span>}
                        </p>
                        <p className="text-[10px] text-text-muted">{mail.mail_state}</p>
                      </div>
                      <p className="mt-1 text-[11px] text-text-muted">
                        Absender: <span className="text-text-primary">{mail.sender || '—'}</span> | Stage:{' '}
                        <span className="text-text-primary">{mail.in_stage == null ? '—' : mail.in_stage ? 'ja' : 'nein'}</span>
                      </p>
                    </div>
                  )
                })}
              </div>
            </div>
          )}

          {queueStats && (
            <div className="mt-3 rounded border border-accent-soft/40 bg-accent-soft/10 p-3 text-xs">
              <p className="text-text-primary">Queue (mail_to_classify)</p>
              <p className="text-text-muted">
                Pending: {queueStats.pending} | Staging: {queueStats.staging} | Staged: {queueStats.staged} | Fehler: {queueStats.error}
              </p>
            </div>
          )}

          {cronState && (
            <div className="mt-3 rounded border border-border-glow/40 bg-bg-base/20 p-3 text-xs text-text-muted">
              <p>Cron: <span className="text-text-primary">{cronState.cron_enabled ? 'aktiv' : 'inaktiv'}</span> | Intervall: <span className="text-text-primary">{cronState.cron_interval_minutes} min</span></p>
              <p>Watermark: <span className="text-text-primary">{cronState.last_seen_received_at || '—'}</span></p>
              <p>Letzter Lauf: <span className="text-text-primary">{cronState.last_run_status || '—'}</span></p>
            </div>
          )}

          {kpis && (
            <div className="mt-3 rounded border border-border-glow/40 bg-bg-base/20 p-3 text-xs text-text-muted">
              <p>KPIs: offen {kpis.total_open} | committed {kpis.total_committed} | discarded {kpis.total_discarded}</p>
              <p>Auto-Match-Rate: {(kpis.auto_match_rate * 100).toFixed(1)}% | Review-Rate: {(kpis.review_rate * 100).toFixed(1)}%</p>
            </div>
          )}

          {tracking && (
            <div className="mt-3 rounded border border-border-glow/40 bg-bg-base/20 p-3 text-xs text-text-muted">
              <p>Tracking: Stage {tracking.total_stage} | Queue pending {queueStats?.pending ?? '—'} | committed {kpis?.total_committed ?? '—'}</p>
              <p>OCR failed: {tracking.ocr_failed} | Fehlende Dateien: {tracking.missing_files}</p>
              <p className={tracking.stale_running_runs > 0 || (tracking.running_runs || 0) > 1 ? 'text-warning' : 'text-text-muted'}>
                Running Runs: {tracking.running_runs || 0} | Stale Runs: {tracking.stale_running_runs || 0}
              </p>
            </div>
          )}

          {timesheetConcept && (
            <div className="mt-3 rounded border border-border-glow/40 bg-bg-base/20 p-3 text-xs text-text-muted">
              <p>Timesheet-Domain Konzept: <span className="text-text-primary">{timesheetConcept.domain_table_proposal}</span></p>
            </div>
          )}

          {commitResult && (
            <div className="mt-3 rounded border border-accent-soft/40 bg-accent-soft/10 p-3 text-xs text-text-muted">
              <p>Batch-Commit Ergebnis: verarbeitet {commitResult.total_processed}/{commitResult.total_requested}, Fehler {commitResult.total_failed}, verbleibend {commitResult.remaining}</p>
            </div>
          )}

          {notice && (
            <div className="mt-3">
              <p className="mb-1 text-[11px] uppercase tracking-[0.16em] text-text-muted">Fehler-/Statusprotokoll</p>
              <textarea
                className="h-36 w-full resize-y rounded border border-border bg-bg-elevated px-3 py-2 font-mono text-xs text-text-muted"
                value={notice}
                readOnly
              />
            </div>
          )}
        </aside>
      )}

      <section className="askb-card w-full p-5">
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            className="askb-button-primary px-4 py-2 text-xs uppercase tracking-[0.18em]"
            onClick={() => preflightMutation.mutate()}
            disabled={preflightMutation.isPending}
          >
            {preflightMutation.isPending ? 'Prüft …' : 'Preflight'}
          </button>
          <button
            type="button"
            className="askb-button-primary px-4 py-2 text-xs uppercase tracking-[0.18em]"
            onClick={() => startRunMutation.mutate()}
            disabled={startRunMutation.isPending || run?.status === 'running'}
          >
            {startRunMutation.isPending ? 'Startet …' : 'Queue verarbeiten (50)'}
          </button>
          <button
            type="button"
            className="rounded border border-border-glow/70 px-4 py-2 text-xs uppercase tracking-[0.18em] text-text-primary"
            onClick={() => pauseRunMutation.mutate()}
            disabled={!runId || run?.status !== 'running' || pauseRunMutation.isPending}
          >
            Pausieren
          </button>
          <button
            type="button"
            className="rounded border border-border-glow/70 px-4 py-2 text-xs uppercase tracking-[0.18em] text-text-primary"
            onClick={() => resumeRunMutation.mutate()}
            disabled={!runId || !['paused', 'failed'].includes(run?.status || '') || resumeRunMutation.isPending}
          >
            Fortsetzen
          </button>
          <button
            type="button"
            className="rounded border border-danger/60 px-4 py-2 text-xs uppercase tracking-[0.18em] text-danger"
            onClick={() => cancelRunMutation.mutate()}
            disabled={!runId || ['done', 'cancelled'].includes(run?.status || '') || cancelRunMutation.isPending}
          >
            Abbrechen
          </button>
          <button
            type="button"
            className="rounded border border-danger/60 bg-danger/10 px-4 py-2 text-xs uppercase tracking-[0.18em] text-danger"
            onClick={() => cancelRunningRunsMutation.mutate({ stale_only: false })}
            disabled={cancelRunningRunsMutation.isPending}
          >
            {cancelRunningRunsMutation.isPending ? 'Beendet …' : 'Hängende Runs beenden'}
          </button>
          <button
            type="button"
            className="rounded border border-border-glow/70 px-4 py-2 text-xs uppercase tracking-[0.18em] text-text-primary"
            onClick={() => enrichMutation.mutate()}
            disabled={enrichMutation.isPending}
          >
            {enrichMutation.isPending ? 'OCR läuft …' : 'OCR/Features aktualisieren'}
          </button>
          <button
            type="button"
            className="rounded border border-warning/70 px-4 py-2 text-xs uppercase tracking-[0.18em] text-warning"
            onClick={() => repairMissingMutation.mutate()}
            disabled={repairMissingMutation.isPending}
          >
            {repairMissingMutation.isPending ? 'Repair läuft …' : 'Fehlende Anhänge reparieren'}
          </button>
          <button
            type="button"
            className="rounded border border-accent-soft/70 px-4 py-2 text-xs uppercase tracking-[0.18em] text-accent-soft"
            onClick={() => bulkReclassificationMutation.mutate()}
            disabled={bulkReclassificationMutation.isPending}
          >
            {bulkReclassificationMutation.isPending ? 'Reklassifizierung läuft …' : 'Bulk OCR + Reklassifizierung'}
          </button>
          <button
            type="button"
            className="rounded border border-warning/70 px-4 py-2 text-xs uppercase tracking-[0.18em] text-warning"
            onClick={() => softResetMutation.mutate()}
            disabled={softResetMutation.isPending}
          >
            {softResetMutation.isPending ? 'Reset läuft …' : 'Soft-Reset Stage'}
          </button>
          <button
            type="button"
            className="rounded border border-accent-soft/80 bg-accent-soft/10 px-4 py-2 text-xs uppercase tracking-[0.18em] text-text-primary"
            onClick={() => {
              const selected = visibleIds.filter((id) => selectedIds.has(id))
              if (selected.length > BATCH_MAX) {
                setNotice(`Maximal ${BATCH_MAX} Mails pro Batch erlaubt.`)
                return
              }
              runSequentialCommit(selected)
            }}
            disabled={!selectedCount || commitLocked}
            aria-busy={commitLocked}
            title={
              commitLocked
                ? 'Commit läuft …'
                : !selectedCount
                  ? 'Bitte zuerst Zeilen auswählen (Checkbox links)'
                  : `${selectedCount} Eintrag/Einträge committen`
            }
          >
            {commitLocked ? 'Stapelcommit läuft …' : `Stapelcommit (${selectedCount})`}
          </button>
          <button
            type="button"
            className="rounded border border-red-600/70 bg-red-600/10 px-4 py-2 text-xs uppercase tracking-[0.18em] text-red-500"
            onClick={() => {
              const marked = visibleIds.filter((id) => iaspMarkedIds.has(id))
              if (!marked.length) return
              iaspExcludeBatchMutation.mutate(marked)
            }}
            disabled={!iaspMarkedCount || iaspExcludeBatchMutation.isPending}
            title={
              !iaspMarkedCount
                ? 'Keine IASP-markierten Mails'
                : `${iaspMarkedCount} IASP-Mail(s) ausschließen`
            }
          >
            {iaspExcludeBatchMutation.isPending ? 'IASP Exclude läuft …' : `IASP Exclude (${iaspMarkedCount})`}
          </button>
        </div>
        <div className="mt-3 flex flex-wrap items-center gap-4 text-xs text-text-muted">
          <span className="text-warning">Maximal {BATCH_MAX} ausgewählte Einträge pro Batch.</span>
        </div>

        <p className="mt-3 text-xs text-text-muted">
          Run-/OCR-/Matching-Status befindet sich in der rechten Seitenleiste (Button „Batch-Status“).
        </p>
      </section>

      <section className="askb-card w-full p-5">
        <p className="text-xs uppercase tracking-[0.24em] text-text-muted">Filter</p>
        <div className="mt-3 grid gap-3 md:grid-cols-4">
          <input className="askb-input" placeholder="Suche Betreff/Absender..." value={q} onChange={(e) => setQ(e.target.value)} />
          <select className="askb-input" value={entityKind} onChange={(e) => setEntityKind(e.target.value)}>
            <option value="">Entität: alle</option>
            {ENTITY_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>{opt.label}</option>
            ))}
          </select>
          <select className="askb-input" value={classificationType} onChange={(e) => setClassificationType(e.target.value)}>
            <option value="">Klassifizierung: alle</option>
            {classificationOptions.map((opt) => (
              <option key={opt.value} value={opt.value}>{opt.label}</option>
            ))}
          </select>
          <select className="askb-input" value={matchingStatus} onChange={(e) => setMatchingStatus(e.target.value)}>
            <option value="">Matching: alle</option>
            {MATCHING_STATUS_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>{opt.label}</option>
            ))}
          </select>
          <select className="askb-input" value={attachmentFilter} onChange={(e) => setAttachmentFilter(e.target.value)}>
            <option value="">Anhang: alle</option>
            <option value="with">Mit Anhang</option>
            <option value="without">Kein Anhang</option>
          </select>
          <select className="askb-input" value={sourceFolderId} onChange={(e) => setSourceFolderId(e.target.value)}>
            <option value="">Ordner: alle</option>
            {folderOptions.map((opt) => (
              <option key={opt.id} value={opt.id}>{opt.label}</option>
            ))}
          </select>
          <p className="mt-1 text-xs text-text-muted">
            Stage-1 zeigt alle noch nicht in `documents_email` committeden Einträge.
          </p>
        </div>
      </section>

      <section className="askb-card w-full p-5">
        <p className="text-xs uppercase tracking-[0.24em] text-text-muted">
          Stage-1 Liste ({stageRows.length}/{stageAllRows.length})
        </p>
        <div className="mt-2 flex items-center gap-2 text-xs">
          <button
            type="button"
            className={`rounded border px-2 py-1 uppercase tracking-[0.14em] ${stageViewMode === 'all' ? 'border-success/60 text-success' : 'border-border-glow/40 text-text-muted'}`}
            onClick={() => setStageViewMode('all')}
          >
            Alle Einträge
          </button>
          <button
            type="button"
            className={`rounded border px-2 py-1 uppercase tracking-[0.14em] ${stageViewMode === 'ready' ? 'border-warning/60 text-warning' : 'border-border-glow/40 text-text-muted'}`}
            onClick={() => setStageViewMode('ready')}
          >
            Technisch bereit
          </button>
        </div>
        <p className="mt-2 text-xs text-text-muted">
          Mails erscheinen erst, wenn Batch-Klassifizierung und Matching für die Mail abgeschlossen sind. Spalte „Offen für Commit“ zeigt exakt, was für 100&nbsp;% Matching und Commit noch fehlt.
        </p>
        {documentTypesLoadError && (
          <div className="mt-3 flex items-center gap-3 rounded border border-warning/60 bg-warning/10 px-3 py-2 text-xs text-warning">
            <span className="font-semibold">Dokumententypen konnten nicht geladen werden.</span>
            <span className="text-text-muted">Klassifizierungs- und Dokumenttyp-Auswahl ist eingeschränkt.</span>
            <button
              type="button"
              className="ml-auto rounded border border-warning/50 px-2 py-0.5 text-[11px] uppercase tracking-[0.12em] hover:bg-warning/20"
              onClick={() => documentTypesQuery.refetch()}
            >
              Neu laden
            </button>
          </div>
        )}
        <div className="mt-3 w-full overflow-x-auto">
          <table className="w-full table-fixed border-collapse text-xs">
            <colgroup>
              <col className="w-[4%]" />
              <col className="w-[7%]" />
              <col className="w-[12%]" />
              <col className="w-[10%]" />
              <col className="w-[10%]" />
              <col className="w-[5%]" />
              <col className="w-[14%]" />
              <col className="w-[7%]" />
              <col className="w-[9%]" />
              <col className="w-[7%]" />
              <col className="w-[5%]" />
            </colgroup>
            <thead className="text-text-muted uppercase tracking-[0.16em]">
              <tr>
                <th className="border-b border-border-glow px-2 py-2 text-left">
                  <input
                    type="checkbox"
                    checked={allVisibleSelected}
                    onChange={(event) => {
                      const next = new Set(selectedIds)
                      if (event.target.checked) {
                        for (const id of visibleIds) next.add(id)
                      } else {
                        for (const id of visibleIds) next.delete(id)
                      }
                      setSelectedIds(next)
                    }}
                  />
                </th>
                <th className="border-b border-border-glow px-2 py-2 text-left">Maildatum</th>
                <th className="border-b border-border-glow px-2 py-2 text-left">Absender</th>
                <th className="border-b border-border-glow px-2 py-2 text-left">Betreff</th>
                <th className="border-b border-border-glow px-2 py-2 text-left">Body-Preview</th>
                <th className="border-b border-border-glow px-2 py-2 text-left">Ordner</th>
                <th className="border-b border-border-glow px-2 py-2 text-left min-w-[300px]">Matching</th>
                <th className="border-b border-border-glow px-2 py-2 text-left">Status</th>
                <th className="border-b border-border-glow px-2 py-2 text-left">Offen für Commit</th>
                <th className="border-b border-border-glow px-2 py-2 text-left">Anhänge</th>
                <th className="border-b border-border-glow px-2 py-2 text-left">Commit</th>
              </tr>
            </thead>
            <tbody>
              {stageRows.map((row) => {
                const prematchEntityChoices = prematchFirmChoicesForRow(row)
                const contactOptions = contactChoicesForRow(row)
                const mailClassificationOptions = mailClassificationOptionsForRow(row)
                const hierarchyStep = matchingHierarchyStep(row)
                const expanded = expandedId === row.id
                const liveMail = liveMailByMessageId.get(String(row.message_id))
                const mailFieldStatus = deriveMailMatchingFieldStatus(
                  row,
                  mailClassificationOptions,
                  documentTypes,
                  { contactOptions },
                )
                const mailMatchPercent = percentFromFieldStatus(mailFieldStatus, MAIL_MATCH_KEYS)
                const displayMatchPercent = mailMatchPercent
                const displayMatchQuality = mailMatchPercent >= 90 ? 'green' : mailMatchPercent >= 55 ? 'yellow' : 'red'
                const documentMatchPercent = resolveRowDocumentMatchPercent(row)
                const detectedDocLabel = rowDetectedMailClassificationLabel(row, documentTypes)
                const hasAttachments = Boolean(
                  row.has_attachments
                  || Number(row.attachment_count || 0) > 0,
                )
                const documentMatchDetail = hasAttachments
                  ? (row?.document_matching_summary?.attachment_count
                    ? `${row.document_matching_summary.attachment_count} Anhänge`
                    : (row.attachment_count ? `${row.attachment_count} Anhänge` : '—'))
                  : ''
                const isInvoiceRow = isInvoiceClassification(row.classification_type, row.classification_target_table)
                const fieldCount = isInvoiceRow
                  ? Number(row.invoice_fillable_count || 0)
                  : Number(row.document_fillable_count || 0)
                const fieldTotal = isInvoiceRow
                  ? Number(row.invoice_fillable_total || 0)
                  : Number(row.document_fillable_total || 0)
                const fieldLabel = isInvoiceRow ? 'Rechnungsfelder' : 'Scheinfelder'
                return (
                  <Fragment key={row.id}>
                    <tr
                      key={row.id}
                      className={`border-b border-border-glow/40 align-top hover:bg-bg-base/20 ${expanded ? 'border-l-4 border-accent bg-accent/10' : ''}`}
                      onClick={() => {
                        if (expanded) closeClassificationEditor()
                        setExpandedId(expanded ? null : row.id)
                      }}
                    >
                      <td className="px-2 py-2" onClick={(e) => e.stopPropagation()}>
                        <button
                          type="button"
                          className="mr-2 rounded border border-border-glow/50 px-1.5 py-0.5 text-[10px] text-text-muted"
                          onClick={() => {
                            if (expanded) closeClassificationEditor()
                            setExpandedId(expanded ? null : row.id)
                          }}
                          title={expanded ? 'Details schließen' : 'Details öffnen'}
                        >
                          {expanded ? '▾' : '▸'}
                        </button>
                        <input
                          type="checkbox"
                          checked={selectedIds.has(row.id)}
                          onChange={(event) => {
                            const next = new Set(selectedIds)
                            if (event.target.checked) next.add(row.id)
                            else next.delete(row.id)
                            setSelectedIds(next)
                          }}
                        />
                      </td>
                      <td className="px-2 py-2 text-text-muted">{formatDate(row.received_at)}</td>
                      <td className="px-2 py-2">
                        <div className="flex items-center gap-1.5">
                          <p className="truncate text-text-primary">{row.sender_name || '—'}</p>
                        </div>
                        <p className="truncate text-text-muted">{row.sender_email || '—'}</p>
                        {detectedDocLabel ? (
                          <p className="mt-0.5 truncate text-[10px] text-success">
                            {detectedDocLabel}
                          </p>
                        ) : null}
                        <StageMatchBars
                          mailPercent={mailMatchPercent}
                          mailDetail={row.matching_status || '—'}
                          documentPercent={documentMatchPercent}
                          documentDetail={documentMatchDetail}
                          showDocumentBar={hasAttachments}
                        />
                        {isInvoiceRow && fieldTotal > 0 ? (
                          <p className="mt-0.5 text-[10px] text-text-faint">
                            {fieldLabel}: {fieldCount}/{fieldTotal}
                          </p>
                        ) : null}
                      </td>
                      <td className="px-2 py-2 text-text-primary">{clip(row.subject, 88)}</td>
                      <td className="px-2 py-2 text-text-muted">{clip(row.body_text || row.body_preview, 96)}</td>
                      <td className="px-2 py-2 text-text-muted">{clip(folderDisplayLabel(row), 18)}</td>
                      <td className="px-2 py-2 min-w-[300px]" onClick={(e) => e.stopPropagation()}>
                        <StageMatchingColumn
                          row={row}
                          entityOptions={ENTITY_OPTIONS}
                          prematchEntityOptions={prematchEntityChoices}
                          contactOptions={contactOptions}
                          mailClassificationOptions={mailClassificationOptions}
                          documentTypes={documentTypes}
                          tableSelectClass={MATCHING_SELECT_CLASS}
                          onPatch={(id, payload) => patchMutation.mutate({ id, payload })}
                        />
                        {rowHasMultipleAttachments(row, expandedId === row.id ? attachmentsQuery.data : null) ? (
                          <p className="mt-1 text-[10px] text-text-muted">
                            Dokument-Klassifizierung je Anhang im Detail
                          </p>
                        ) : null}
                      </td>
                      <td className="px-2 py-2" onClick={(e) => e.stopPropagation()}>
                        <select
                          className={TABLE_SELECT_CLASS}
                          value={row.matching_status}
                          onChange={(e) =>
                            patchMutation.mutate({
                              id: row.id,
                              payload: { matching_status: e.target.value },
                            })
                          }
                        >
                          {MATCHING_STATUS_OPTIONS.map((opt) => (
                            <option key={opt.value} value={opt.value}>{opt.label}</option>
                          ))}
                        </select>
                        <div className="mt-1 flex items-center gap-1">
                          <span className={qualityBadgeClass(displayMatchQuality)}>{displayMatchQuality}</span>
                          <span className="text-[10px] text-text-muted">
                            {`${displayMatchPercent}%`}
                          </span>
                        </div>
                        {rowBatchConflictBadge(row) ? (
                          <p className="mt-1">
                            <span className="rounded px-1.5 py-0.5 text-[10px] bg-warning/20 text-warning">
                              {rowBatchConflictBadge(row).label}
                            </span>
                          </p>
                        ) : null}
                        <p className="mt-1 text-[10px] text-text-muted">{row.stage_processing_status || row.processing_state}</p>
                        {row.iasp_related && (
                          <span className="mt-1 inline-block rounded bg-red-600 px-1 py-0.5 text-[9px] font-semibold uppercase tracking-wide text-white">
                            IASP
                          </span>
                        )}
                        <div className="mt-1">
                          <label
                            className="flex cursor-pointer items-center gap-1 text-[9px] text-warning"
                            title="IASP markieren — wird beim Stapel-Exclude aus Stage entfernt"
                          >
                            <input
                              type="checkbox"
                              className="accent-warning"
                              checked={iaspMarkedIds.has(row.id)}
                              onClick={(e) => e.stopPropagation()}
                              onChange={(e) => {
                                setIaspMarkedIds((prev) => {
                                  const next = new Set(prev)
                                  if (e.target.checked) {
                                    next.add(row.id)
                                  } else {
                                    next.delete(row.id)
                                  }
                                  return next
                                })
                              }}
                            />
                            IASP
                          </label>
                        </div>
                      </td>
                      <td className="px-2 py-2">
                        <p
                          className={[
                            'text-[10px] leading-snug',
                            row.is_ready_for_stage_list ? 'text-success' : 'text-warning',
                          ].join(' ')}
                        >
                          {formatStageReadyReasons(row, liveMail)}
                        </p>
                      </td>
                      <td className="px-2 py-2" onClick={(e) => e.stopPropagation()}>
                        <span className="text-text-primary">{stageRowAttachmentLabel(row)}</span>
                      </td>
                      <td className="px-2 py-2" onClick={(e) => e.stopPropagation()}>
                        {(() => {
                          const blockReason = commitBlockReason(row, approvedEnrichments, forceCommitOverrides)
                          const buttonTitle = commitLocked
                            ? 'Commit läuft …'
                            : blockReason
                              ? `Commit blockiert: ${blockReason}`
                              : 'Diesen Eintrag committen'
                          return (
                            <>
                              <button
                                type="button"
                                className="rounded border border-success/60 px-2 py-1 text-[10px] uppercase tracking-[0.16em] text-success hover:bg-success/10"
                                onClick={() => runSequentialCommit([row.id])}
                                title={buttonTitle}
                                disabled={
                                  commitLocked
                                  || enrichmentsBlockCommit(row, approvedEnrichments)
                                }
                              >
                                Commit (1)
                              </button>
                              {blockReason ? (
                                <p className="mt-1 text-[10px] leading-snug text-warning" title={blockReason}>
                                  {blockReason}
                                </p>
                              ) : null}
                            </>
                          )
                        })()}
                      </td>
                    </tr>
                    {expanded && (
                      <tr className="border-b border-border-glow/20 bg-bg-base/20">
                        <td colSpan={11} className="px-3 py-3 text-xs">
                          <StageItemDetailPanel
                            row={row}
                            hierarchyStep={hierarchyStep}
                            research={researchQuery.data && expandedId === row.id ? researchQuery.data : null}
                            classificationBundle={
                              classificationBundleQuery.data && expandedId === row.id
                                ? classificationBundleQuery.data
                                : null
                            }
                          />
                          {pendingEnrichmentsForRow(row).length > 0 && (
                            <div className="mt-3 rounded border border-accent-soft/40 bg-bg-base/10 p-3">
                              <p className="text-[10px] uppercase tracking-[0.16em] text-text-muted">
                                Stammdaten ergänzen (Step 7, optional — blockiert den Commit nicht)
                              </p>
                              <ul className="mt-2 space-y-3 text-xs">
                                {pendingEnrichmentsForRow(row).map((enrichment, idx) => (
                                  <li key={`${row.id}-enr-${idx}`}>
                                    {enrichment.form_code === 'add_account_data' ? (
                                      <Step7AddAccountForm row={row} enrichment={enrichment} />
                                    ) : enrichment.form_code === 'add_address_data' ? (
                                      <Step7AddAddressForm row={row} enrichment={enrichment} />
                                    ) : (
                                      <span className="text-text-muted">{enrichment.form_code} — {enrichment.status}</span>
                                    )}
                                  </li>
                                ))}
                              </ul>
                            </div>
                          )}
                          {expandedId === row.id && !rowHasMultipleAttachments(row, attachmentsQuery.data) && (
                            <ClassificationWorkspace
                              itemId={row.id}
                              classificationType={row.classification_type}
                              row={row}
                              onApplyAction={({ action_type, payload }) => {
                                applyActionMutation.mutate({
                                  id: row.id,
                                  action_type,
                                  payload,
                                })
                              }}
                              onOpenCreateForm={(action, suggestion, research) => {
                                openCreateForm(row, action, suggestion, research)
                              }}
                              research={researchQuery.data}
                            />
                          )}
                          {expandedId === row.id && (
                            <div className="mt-3 rounded border border-border-glow/30 bg-bg-base/10 p-2">
                              <p className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Audit Events</p>
                              {(actionEventsQuery.data || []).slice(0, 5).map((ev) => (
                                <p key={ev.id} className="text-text-primary">
                                  {ev.created_at}: {ev.action_type} ({ev.result_status}) - {ev.message || '—'}
                                </p>
                              ))}
                              {!actionEventsQuery.data?.length && <p className="text-text-muted">Noch keine Events.</p>}
                            </div>
                          )}
                          {expandedId === row.id && (
                            <div className="mt-3 rounded border border-border-glow/40 bg-bg-base/20 p-3">
                              <p className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Anhänge</p>
                              <div className="mt-2 space-y-2 text-xs">
                                {!!attachmentsQuery.data?.length && (
                                  <div className="flex flex-wrap gap-2">
                                    {attachmentsQuery.data.length > 1 && (
                                      <div>
                                        <button
                                          type="button"
                                          className="rounded border border-success/60 px-2 py-1 text-[10px] uppercase tracking-[0.16em] text-success hover:bg-success/10"
                                          onClick={() => runSequentialCommit([row.id])}
                                          disabled={commitLocked}
                                        >
                                          Alle Anhänge committen (1)
                                        </button>
                                      </div>
                                    )}
                                  </div>
                                )}
                                {(attachmentsQuery.isPending || attachmentsQuery.isLoading) && (
                                  <p className="text-text-muted">Anhänge werden geladen…</p>
                                )}
                                {attachmentsQuery.isError && (
                                  <div className="space-y-2">
                                    <div className="flex flex-wrap items-center gap-2">
                                      <p className="text-warning">
                                        Anhänge konnten nicht geladen werden: {formatAttachmentsLoadError(attachmentsQuery.error)}
                                      </p>
                                      <button
                                        type="button"
                                        className="rounded border border-warning/60 px-2 py-1 text-[10px] uppercase tracking-[0.16em] text-warning"
                                        onClick={() => attachmentsQuery.refetch()}
                                        disabled={attachmentsQuery.isFetching}
                                      >
                                        {attachmentsQuery.isFetching ? 'Lädt…' : 'Erneut laden'}
                                      </button>
                                      {isStageItemMissingCommitError(attachmentsQuery.error?.response?.data?.detail) && row?.message_id && (
                                        <button
                                          type="button"
                                          className="rounded border border-accent/60 px-2 py-1 text-[10px] uppercase tracking-[0.16em] text-accent hover:bg-accent/10"
                                          onClick={() => setGraphPreviewMessageId(row.message_id)}
                                          disabled={graphPreviewQuery.isFetching}
                                        >
                                          {graphPreviewQuery.isFetching ? 'Lädt…' : 'Aus Graph laden'}
                                        </button>
                                      )}
                                    </div>
                                    {graphPreviewMessageId === row?.message_id && (graphPreviewQuery.data || graphPreviewQuery.isError) && (
                                      <div className="rounded border border-accent/30 bg-bg-base/20 p-2 text-xs">
                                        <p className="text-[10px] uppercase tracking-[0.16em] text-accent mb-1">Graph-Vorschau (nur Anzeige)</p>
                                        {graphPreviewQuery.isError && (
                                          <p className="text-warning">Graph-Fehler: {String(graphPreviewQuery.error?.message || '')}</p>
                                        )}
                                        {(graphPreviewQuery.data || []).map((att) => (
                                          <div key={att.id} className="flex items-center gap-2 py-0.5">
                                            <span className="text-text-muted">{att.mime_type}</span>
                                            <span className="text-text-primary">{att.name}</span>
                                            <span className="text-text-muted">{att.size_bytes ? `${Math.round(att.size_bytes / 1024)} KB` : ''}</span>
                                          </div>
                                        ))}
                                        {!graphPreviewQuery.data?.length && !graphPreviewQuery.isError && (
                                          <p className="text-text-muted">Keine Anhänge in Graph gefunden.</p>
                                        )}
                                      </div>
                                    )}
                                  </div>
                                )}
                                {(attachmentsQuery.data || []).map((a) => {
                                  const attachmentPreview = classificationBundleQuery.data?.attachment_matching_previews?.find(
                                    (preview) => String(preview?.attachment_id || '') === String(a.id),
                                  )
                                  const docClassOptions = attachmentClassificationSelectOptionsForRow(row, a)
                                  const docClassValue = attachmentClassificationSelectValue(a, row)
                                  // Use the attachment-level override_entity_kind when set so that
                                  // the entity dropdown shows the correct list after a kind change.
                                  const _attachmentKind = a?.override_entity_kind || row.entity_kind
                                  const entityChoices = entityChoicesForRow({ ...row, entity_kind: _attachmentKind })
                                  const attachmentFieldStatus = deriveAttachmentMatchingFieldStatus(
                                    attachmentPreview,
                                    row,
                                    docClassOptions,
                                    a,
                                  )
                                  const attachmentMatchPercent = documentMatchPercentFromFieldStatus(attachmentFieldStatus)
                                    ?? resolveRowDocumentMatchPercent(row)
                                  return (
                                  <div key={a.id} className="rounded border border-border-glow/40 bg-bg-base/30 px-3 py-2">
                                    <div className="grid gap-3 lg:grid-cols-[minmax(0,1fr)_minmax(260px,1fr)_minmax(140px,180px)]">
                                      <div className="min-w-0">
                                    <p className="text-text-primary">{a.attachment_name}</p>
                                    <label className="mt-1 flex items-center gap-2 text-[11px] text-text-muted">
                                      <input
                                        type="checkbox"
                                        checked={!a.exclude_from_commit}
                                        onChange={(event) =>
                                          patchAttachmentMutation.mutate({
                                            attachmentId: a.id,
                                            payload: {
                                              exclude_from_commit: !event.target.checked,
                                              exclude_reason_code: !event.target.checked ? 'manual_unchecked_in_stage' : null,
                                            },
                                          })
                                        }
                                        disabled={patchAttachmentMutation.isPending}
                                      />
                                      Committen
                                      {a.exclude_from_commit && (
                                        <span className="text-warning">
                                          (ausgeschlossen{a.exclude_reason_code ? `: ${a.exclude_reason_code}` : ''})
                                        </span>
                                      )}
                                    </label>
                                    <p className="text-text-muted">{a.mime_type || '—'} | {a.size_bytes || 0} bytes</p>
                                    <p className="text-text-muted break-all">hash: {a.file_hash}</p>
                                    <p className="text-text-muted break-all">doc: {a.existing_document_id || '—'}</p>
                                    <p className="text-text-muted">
                                      OCR: {(a.analysis_status === 'ready' && !a.text_is_empty) ? 'nicht erforderlich' : a.ocr_status} | Text leer: {a.text_is_empty ? 'ja' : 'nein'}
                                    </p>
                                    {isPdfNoTextLayerAttachment(a) && (
                                      <p className="text-warning">
                                        PDF sichtbar, aber kein Textlayer — Vision-OCR ausstehend. Bitte „OCR/Analyse“ starten.
                                      </p>
                                    )}
                                    {a.analysis_status && (
                                      <p className="text-text-muted">Analyse: {a.analysis_status}</p>
                                    )}
                                    {a.analysis_error && (
                                      <p className="text-warning break-all">Analysefehler: {a.analysis_error}</p>
                                    )}
                                    {(isFullInvoiceContext(row, a, attachmentsQuery.data) || isRechnungsanhangContext(row, a, attachmentsQuery.data)) ? (
                                      <>
                                        <p className="text-text-muted">
                                          Rechnungsfelder befüllbar: {a.invoice_fillable_count || 0}/{a.invoice_fillable_total || 0}
                                        </p>
                                        {!!a.invoice_fillable_fields?.length && (
                                          <p className="text-text-muted break-words">
                                            Felder: {a.invoice_fillable_fields.join(', ')}
                                          </p>
                                        )}
                                      </>
                                    ) : (
                                      <p className="text-text-muted">
                                        {documentFormLabelForType(docClassValue)} befüllbar: {a.document_fillable_count || 0}/{a.document_fillable_total || 0}
                                      </p>
                                    )}
                                    {a.is_broken && (
                                      <p className="text-danger">Anhang ist als broken markiert (Datei fehlt/defekt).</p>
                                    )}
                                    {a.existing_document_file_available && (
                                      <p className="text-success">Duplikat-Datei ist ueber vorhandenes Dokument aufloesbar.</p>
                                    )}
                                    <p className="text-text-muted break-all">Klassifizierung-Hinweis: {a.extracted_classification || '—'}</p>
                                    <DocTypeBuzzwordInlinePanel
                                      row={row}
                                      attachment={a}
                                      docClassificationOptions={docClassOptions}
                                      docClassificationValue={docClassValue}
                                    />
                                    {a.translation_text_de && (
                                      <p className="text-text-muted break-all">Übersetzung (DE): {clip(a.translation_text_de, 220)}</p>
                                    )}
                                    {isSpreadsheetAttachment(a) && (
                                      <p className="text-text-muted">
                                        Excel: Tabellenvorschau im Dokument-Viewer verfügbar.
                                      </p>
                                    )}
                                    <div className="mt-1 flex flex-wrap items-center gap-2">
                                      <p className={a.is_duplicate ? 'text-warning' : 'text-success'}>
                                        {a.is_duplicate ? 'Duplikat / bereits vorhanden' : 'Neu'}
                                      </p>
                                      <button
                                        type="button"
                                        className="rounded border border-accent-soft/60 px-2 py-1 text-[10px] uppercase tracking-[0.16em] text-text-primary"
                                        onClick={() => setSelectedAttachment(a)}
                                      >
                                        Dokument ansehen
                                      </button>
                                      {selectedAttachment?.id === a.id && (
                                        <button
                                          type="button"
                                          className="rounded border border-warning/60 px-2 py-1 text-[10px] uppercase tracking-[0.16em] text-warning"
                                          onClick={() => closeClassificationEditor()}
                                        >
                                          Dokument schliessen
                                        </button>
                                      )}
                                      <button
                                        type="button"
                                        className="rounded border border-accent-soft/60 px-2 py-1 text-[10px] uppercase tracking-[0.16em] text-text-primary"
                                        onClick={() =>
                                          setReclassifyDialog({
                                            scope: 'stage-attachment',
                                            targetId: a.id,
                                            documentTypeCode: attachmentClassificationSelectValue(a, row) || a.extracted_classification || a.classification_hint || '',
                                            entityKind: row.entity_kind || 'unknown',
                                            prematchEntityId: row.prematch_entity_id || '',
                                            prematchLabel: row.prematch_label || '',
                                          })
                                        }
                                      >
                                        Neuklassifizieren
                                      </button>
                                      <button
                                        type="button"
                                        className="rounded border border-success/60 px-2 py-1 text-[10px] uppercase tracking-[0.16em] text-success"
                                        onClick={() => openClassificationEditor(row, a)}
                                      >
                                        Klassifizierung
                                      </button>
                                      <button
                                        type="button"
                                        className="rounded border border-warning/60 px-2 py-1 text-[10px] uppercase tracking-[0.16em] text-warning"
                                        onClick={() => analyzeAttachmentMutation.mutate({ attachmentId: a.id, force: true })}
                                        disabled={analyzeAttachmentMutation.isPending && activeAnalyzeAttachmentId === String(a.id)}
                                      >
                                        {(a.analysis_status === 'ready' && !a.text_is_empty)
                                          ? 'Analyse fertig'
                                          : (a.is_duplicate && a.existing_document_id && Number(a.invoice_fillable_count || 0) >= 8)
                                          ? 'OCR optional (Duplikat)'
                                          : ((a.analysis_status === 'processing') || (analyzeAttachmentMutation.isPending && activeAnalyzeAttachmentId === String(a.id)))
                                          ? 'OCR läuft …'
                                          : 'OCR/Analyse'}
                                      </button>
                                      {(String(a.attachment_name || '').toLowerCase().endsWith('.pdf') || String(a.mime_type || '').includes('pdf')) && (
                                        <span className="flex items-center gap-1">
                                          <select
                                            className="rounded border border-border-glow/40 bg-bg-base px-1 py-0.5 text-[10px] text-text-muted"
                                            value={splitPreselect[a.id] || ''}
                                            onChange={(e) => setSplitPreselect((p) => ({ ...p, [a.id]: e.target.value }))}
                                            title="Dokumenttyp vorwählen (optional)"
                                          >
                                            <option value="">Typ (optional)</option>
                                            {docClassOptions.map((opt) => (
                                              <option key={opt.value} value={opt.value}>{opt.label}</option>
                                            ))}
                                          </select>
                                          <button
                                            type="button"
                                            className="rounded border border-info/60 px-2 py-1 text-[10px] uppercase tracking-[0.16em] text-info disabled:opacity-40"
                                            disabled={splitAttachmentPagesMutation.isPending}
                                            onClick={() =>
                                              splitAttachmentPagesMutation.mutate({
                                                attachmentId: a.id,
                                                itemId: row.id,
                                                documentTypeCode: splitPreselect[a.id] || null,
                                              })
                                            }
                                          >
                                            In Seiten aufteilen
                                          </button>
                                        </span>
                                      )}
                                      <button
                                        type="button"
                                        className="text-[10px] uppercase tracking-[0.16em] text-accent-soft underline"
                                        onClick={() =>
                                          downloadAttachmentMutation.mutate({
                                            id: a.id,
                                            filename: a.attachment_name || 'attachment',
                                          })
                                        }
                                        disabled={downloadAttachmentMutation.isPending}
                                      >
                                        Download
                                      </button>
                                    </div>
                                      </div>
                                      <StageAttachmentMatchingColumn
                                        row={row}
                                        attachment={a}
                                        preview={attachmentPreview}
                                        entityOptions={ENTITY_OPTIONS}
                                        prematchEntityOptions={prematchEntityChoices}
                                        contactOptions={contactOptions}
                                        docClassificationOptions={docClassOptions}
                                        docClassificationValue={docClassValue}
                                        tableSelectClass={MATCHING_SELECT_CLASS}
                                        onPatchMail={(id, payload) => patchMutation.mutate({ id, payload })}
                                        onPatchAttachment={(attachmentId, payload) => patchAttachmentMutation.mutate({ attachmentId, payload })}
                                      />
                                      <div>
                                        <StageMatchBars
                                          mailPercent={attachmentMatchPercent}
                                          mailDetail={`${attachmentMatchPercent}%`}
                                          showDocumentBar={false}
                                          mailLabel="Dokument-Matching"
                                        />
                                      </div>
                                    </div>
                                    {rowHasMultipleAttachments(row, attachmentsQuery.data) && (
                                      <ClassificationWorkspace
                                        itemId={row.id}
                                        attachmentId={a.id}
                                        classificationType={attachmentClassificationSelectValue(a, row)}
                                        row={row}
                                        onApplyAction={({ action_type, payload }) => {
                                          applyActionMutation.mutate({
                                            id: row.id,
                                            action_type,
                                            payload,
                                          })
                                        }}
                                        onOpenCreateForm={(action, suggestion, researchData) => {
                                          openCreateForm(row, action, suggestion, researchData)
                                        }}
                                        research={researchQuery.data}
                                      />
                                    )}
                                    {selectedAttachment?.id === a.id && (currentAttachment?.mail_stage_item_id === row.id || selectedAttachment.mail_stage_item_id === row.id) && (
                                  <div className="mt-3 rounded border border-accent-soft/40 bg-bg-base/10 p-3">
                                    <div className="flex items-start justify-between gap-2">
                                      <p className="text-[10px] uppercase tracking-[0.16em] text-text-muted">
                                        {isRechnungsanhangContext(row, currentAttachment || selectedAttachment, attachmentsQuery.data)
                                          ? 'Inline-Rechnungsanhang'
                                          : isFullInvoiceContext(row, currentAttachment || selectedAttachment, attachmentsQuery.data)
                                            ? 'Inline-Rechnungsklassifizierung'
                                            : isTimesheetContext(row, currentAttachment || selectedAttachment, attachmentsQuery.data)
                                              ? 'Inline-Stundenzettel'
                                              : 'Inline-Dokumentklassifizierung'}
                                      </p>
                                      <button
                                        type="button"
                                        className="shrink-0 rounded border border-border-glow/60 px-2 py-1 text-[10px] uppercase tracking-[0.16em] text-text-muted hover:text-text-primary"
                                        onClick={() => setSelectedAttachment(null)}
                                        title="Dokumentansicht einklappen (Esc)"
                                      >
                                        Einklappen
                                      </button>
                                    </div>
                                    <div className="mt-2 grid gap-3 lg:grid-cols-2">
                                      <div className="rounded border border-border-glow/40 bg-bg-base/20 p-2">
                                        <p className="mb-2 text-xs text-text-muted">
                                          Dokument: {currentAttachment?.attachment_name || selectedAttachment.attachment_name}
                                        </p>
                                        {(currentAttachment?.office_source_note || selectedAttachment?.office_source_note) && (
                                          <p className="mb-2 text-xs text-text-muted">
                                            {currentAttachment?.office_source_note || selectedAttachment?.office_source_note}
                                          </p>
                                        )}
                                        {isPdfNoTextLayerAttachment(currentAttachment || selectedAttachment) && (
                                          <p className="mb-2 text-xs text-warning">
                                            PDF sichtbar, aber kein Textlayer — Vision-OCR ausstehend.
                                          </p>
                                        )}
                                        <DocumentViewTabs
                                          attachment={currentAttachment || selectedAttachment}
                                          renderPreview={
                                            isSpreadsheetAttachment(currentAttachment || selectedAttachment)
                                              ? () => (
                                                <div>
                                                  {(spreadsheetPreviewQuery.isPending || spreadsheetPreviewQuery.isLoading) && (
                                                    <p className="text-xs text-text-muted">Lade Tabellenvorschau…</p>
                                                  )}
                                                  {spreadsheetPreviewQuery.isError && (
                                                    <p className="text-xs text-warning">
                                                      Tabellenvorschau nicht verfügbar — Download nutzen.
                                                    </p>
                                                  )}
                                                  {spreadsheetPreviewQuery.data?.sheets?.map((sheet) => (
                                                    <div key={sheet.name || 'sheet'} className="mb-3">
                                                      <p className="mb-1 text-[10px] uppercase tracking-[0.16em] text-text-muted">
                                                        {sheet.name || 'Sheet'}
                                                      </p>
                                                      <div className="max-h-[50vh] overflow-auto">
                                                        <table className="w-full border-collapse text-xs">
                                                          {!!sheet.headers?.length && (
                                                            <thead>
                                                              <tr>
                                                                {sheet.headers.map((header, idx) => (
                                                                  <th key={`h-${idx}`} className="border border-border-glow/40 px-1 py-0.5 text-left font-medium">
                                                                    {header || '—'}
                                                                  </th>
                                                                ))}
                                                              </tr>
                                                            </thead>
                                                          )}
                                                          <tbody>
                                                            {(sheet.rows || []).map((rowCells, rowIdx) => (
                                                              <tr key={`r-${rowIdx}`}>
                                                                {(rowCells || []).map((cell, cellIdx) => (
                                                                  <td key={`c-${rowIdx}-${cellIdx}`} className="border border-border-glow/30 px-1 py-0.5">
                                                                    {cell || ''}
                                                                  </td>
                                                                ))}
                                                              </tr>
                                                            ))}
                                                          </tbody>
                                                        </table>
                                                      </div>
                                                    </div>
                                                  ))}
                                                  {spreadsheetPreviewQuery.data?.truncated && (
                                                    <p className="text-[10px] text-text-muted">Vorschau gekürzt (max. 50 Zeilen).</p>
                                                  )}
                                                </div>
                                              )
                                              : undefined
                                          }
                                        />
                                        {(currentAttachment?.preview_pdf_available || selectedAttachment?.preview_pdf_available) && (
                                          <div className="mt-2 flex flex-wrap gap-2">
                                            <button
                                              type="button"
                                              className="text-[10px] uppercase tracking-[0.16em] text-accent-soft underline"
                                              onClick={() =>
                                                downloadAttachmentMutation.mutate({
                                                  id: (currentAttachment || selectedAttachment).id,
                                                  filename: `${((currentAttachment || selectedAttachment).attachment_name || 'document').replace(/\.[^.]+$/, '')}.pdf`,
                                                  params: { variant: 'preview' },
                                                })
                                              }
                                              disabled={downloadAttachmentMutation.isPending}
                                            >
                                              PDF herunterladen
                                            </button>
                                            <button
                                              type="button"
                                              className="text-[10px] uppercase tracking-[0.16em] text-accent-soft underline"
                                              onClick={() =>
                                                downloadAttachmentMutation.mutate({
                                                  id: (currentAttachment || selectedAttachment).id,
                                                  filename: (currentAttachment || selectedAttachment).attachment_name || 'original.docx',
                                                  params: { variant: 'source' },
                                                })
                                              }
                                              disabled={downloadAttachmentMutation.isPending}
                                            >
                                              Original DOCX
                                            </button>
                                          </div>
                                        )}
                                      </div>
                                      <div className="rounded border border-border-glow/40 bg-bg-base/20 p-2">
                                        {isRechnungsanhangContext(row, currentAttachment || selectedAttachment, attachmentsQuery.data) ? (
                                          <>
                                            <p className="mb-2 text-xs text-text-muted">
                                              Rechnungsanhang: {currentAttachment?.invoice_fillable_count || 0}/{currentAttachment?.invoice_fillable_total || 0} befüllbar
                                              {currentAttachment?.preview_cache_stale ? ' (Prefill veraltet — OCR/Analyse starten)' : ''}
                                            </p>
                                            {invoiceAttachmentForm?.attachmentId === (currentAttachment?.id || selectedAttachment.id) ? (
                                              <>
                                                <DocumentFormRenderer
                                                  module={invoiceAttachmentFormModule}
                                                  values={invoiceAttachmentForm.values}
                                                  fieldMeta={currentAttachment?.invoice_field_meta || {}}
                                                  currency={String(invoiceAttachmentForm.currency || 'EUR')}
                                                  visibleKeys={INVOICE_ATTACHMENT_FORM_FIELD_ORDER.filter((key) => key in invoiceAttachmentForm.values)}
                                                  onChange={(key, value) =>
                                                    setInvoiceAttachmentForm((prev) => ({
                                                      ...prev,
                                                      values: { ...prev.values, [key]: value },
                                                    }))
                                                  }
                                                  onBlurField={(key) => {
                                                    if (key === 'value_net_euro') {
                                                      setInvoiceAttachmentForm((prev) => ({
                                                        ...prev,
                                                        values: {
                                                          ...prev.values,
                                                          [key]: formatMoneyField(prev.values[key], prev.currency || 'EUR'),
                                                        },
                                                      }))
                                                    }
                                                  }}
                                                />
                                                <div className="mt-3 flex flex-wrap gap-2">
                                                  <button
                                                    type="button"
                                                    className="askb-button-primary px-4 py-2 text-xs uppercase tracking-[0.16em]"
                                                    onClick={() => submitInvoiceAttachmentForm({ mode: 'save' })}
                                                    disabled={upsertAttachmentInvoiceAttachmentMutation.isPending}
                                                  >
                                                    Speichern
                                                  </button>
                                                  <button
                                                    type="button"
                                                    className="rounded border border-success/60 px-4 py-2 text-xs uppercase tracking-[0.16em] text-success"
                                                    onClick={() => submitInvoiceAttachmentForm({ mode: 'finalize' })}
                                                    disabled={upsertAttachmentInvoiceAttachmentMutation.isPending}
                                                  >
                                                    Klassifizierung abschließen
                                                  </button>
                                                  <button
                                                    type="button"
                                                    className="rounded border border-border-glow/60 px-4 py-2 text-xs uppercase tracking-[0.16em] text-text-muted"
                                                    onClick={closeClassificationEditor}
                                                  >
                                                    Editor schließen
                                                  </button>
                                                </div>
                                              </>
                                            ) : (
                                              <button
                                                type="button"
                                                className="rounded border border-success/60 px-3 py-2 text-xs uppercase tracking-[0.16em] text-success"
                                                onClick={() => startInvoiceAttachmentForm(
                                                  row,
                                                  currentAttachment || selectedAttachment,
                                                  { ...((currentAttachment || selectedAttachment).invoice_prefill || {}) },
                                                )}
                                              >
                                                Rechnungsanhang bearbeiten
                                              </button>
                                            )}
                                          </>
                                        ) : isFullInvoiceContext(row, currentAttachment || selectedAttachment, attachmentsQuery.data) ? (
                                          <>
                                            <p className="mb-2 text-xs text-text-muted">
                                              Rechnungsfelder: {currentAttachment?.invoice_fillable_count || 0}/{currentAttachment?.invoice_fillable_total || 0} befüllbar
                                            </p>
                                            {invoiceForm?.attachmentId === (currentAttachment?.id || selectedAttachment.id) ? (
                                              <>
                                                <DocumentFormRenderer
                                                  module={invoiceIncomingFormModule}
                                                  values={invoiceForm.values}
                                                  fieldMeta={buildInvoiceBezugFieldMeta(
                                                    invoiceForm.values,
                                                    entityOptionsByKind,
                                                    currentAttachment?.invoice_field_meta || {},
                                                  )}
                                                  currency={String(invoiceForm.currency || invoiceForm.values.currency || 'EUR')}
                                                  visibleKeys={INVOICE_FORM_FIELD_ORDER.filter((key) => key in invoiceForm.values)}
                                                  onChange={(key, value) =>
                                                    setInvoiceForm((prev) => ({
                                                      ...prev,
                                                      values: { ...prev.values, [key]: value },
                                                    }))
                                                  }
                                                  onBlurField={(key) => {
                                                    if (MONEY_FIELDS.has(key)) {
                                                      setInvoiceForm((prev) => ({
                                                        ...prev,
                                                        values: {
                                                          ...prev.values,
                                                          [key]: formatMoneyField(prev.values[key], prev.currency || prev.values.currency || 'EUR'),
                                                        },
                                                      }))
                                                      return
                                                    }
                                                    if (PERCENT_FIELDS.has(key)) {
                                                      setInvoiceForm((prev) => ({
                                                        ...prev,
                                                        values: {
                                                          ...prev.values,
                                                          [key]: formatPercentField(prev.values[key]),
                                                        },
                                                      }))
                                                    }
                                                  }}
                                                />
                                                <div className="mt-3 flex flex-wrap gap-2">
                                                  <button
                                                    type="button"
                                                    className="askb-button-primary px-4 py-2 text-xs uppercase tracking-[0.16em]"
                                                    onClick={() => submitInvoiceForm({ mode: 'save' })}
                                                    disabled={upsertAttachmentInvoiceMutation.isPending}
                                                  >
                                                    Speichern
                                                  </button>
                                                  <button
                                                    type="button"
                                                    className="rounded border border-success/60 px-4 py-2 text-xs uppercase tracking-[0.16em] text-success"
                                                    onClick={() => submitInvoiceForm({ mode: 'finalize' })}
                                                    disabled={upsertAttachmentInvoiceMutation.isPending}
                                                  >
                                                    Klassifizierung abschließen
                                                  </button>
                                                  <button
                                                    type="button"
                                                    className="rounded border border-border-glow/60 px-4 py-2 text-xs uppercase tracking-[0.16em] text-text-muted"
                                                    onClick={closeClassificationEditor}
                                                  >
                                                    Editor schließen
                                                  </button>
                                                </div>
                                              </>
                                            ) : (
                                              <button
                                                type="button"
                                                className="rounded border border-success/60 px-3 py-2 text-xs uppercase tracking-[0.16em] text-success"
                                                onClick={() => startInvoiceForm(
                                                  row,
                                                  currentAttachment || selectedAttachment,
                                                  { ...((currentAttachment || selectedAttachment).invoice_prefill || {}) },
                                                )}
                                              >
                                                Rechnungsklassifizierung öffnen
                                              </button>
                                            )}
                                          </>
                                        ) : (
                                          <>
                                            <p className="mb-2 text-xs text-text-muted">
                                              {documentFormLabelForType(
                                                attachmentClassificationSelectValue((attachmentsQuery.data || []).find((x) => x.id === a.id) || a, row),
                                              )}{' '}
                                              für{' '}
                                              {attachmentClassificationSelectValue((attachmentsQuery.data || []).find((x) => x.id === a.id) || a, row) || 'nicht gesetzt'}
                                              {' — '}
                                              {currentAttachment?.document_fillable_count || 0}/{currentAttachment?.document_fillable_total || 0} befüllbar
                                            </p>
                                            {(currentAttachment?.document_subtype
                                              || currentAttachment?.timesheet_extraction_quality
                                              || currentAttachment?.timesheet_needs_vision
                                              || currentAttachment?.timesheet_page_count) && (
                                              <div className="mb-2 flex flex-wrap items-center gap-2">
                                                {currentAttachment?.document_subtype && (
                                                  <span className="rounded border border-border-glow/60 px-2 py-0.5 text-[10px] uppercase tracking-[0.16em] text-text-muted">
                                                    {TIMESHEET_SUBTYPE_LABELS[currentAttachment.document_subtype] || currentAttachment.document_subtype}
                                                  </span>
                                                )}
                                                {currentAttachment?.timesheet_page_count > 1 && (
                                                  <span className="rounded border border-border-glow/60 px-2 py-0.5 text-[10px] uppercase tracking-[0.16em] text-text-muted">
                                                    Seite {(currentAttachment.timesheet_page_index ?? 0) + 1}/{currentAttachment.timesheet_page_count}
                                                  </span>
                                                )}
                                                {currentAttachment?.timesheet_extraction_quality && (
                                                  <span className={`rounded px-2 py-0.5 text-[10px] uppercase tracking-[0.16em] ${
                                                    currentAttachment.timesheet_extraction_quality === 'high'
                                                      ? 'bg-success/20 text-success'
                                                      : currentAttachment.timesheet_extraction_quality === 'partial'
                                                        ? 'bg-warning/20 text-warning'
                                                        : 'bg-danger/20 text-danger'
                                                  }`}>
                                                    {currentAttachment.timesheet_extraction_quality}
                                                  </span>
                                                )}
                                                {currentAttachment?.timesheet_needs_vision && (
                                                  <button
                                                    type="button"
                                                    className="rounded border border-warning/60 px-2 py-0.5 text-[10px] uppercase tracking-[0.16em] text-warning"
                                                    onClick={() => analyzeAttachmentMutation.mutate({ attachmentId: a.id, forceVision: true })}
                                                    disabled={analyzeAttachmentMutation.isPending && activeAnalyzeAttachmentId === String(a.id)}
                                                  >
                                                    Vision-OCR starten
                                                  </button>
                                                )}
                                              </div>
                                            )}
                                            <div className="grid gap-2 md:grid-cols-2">
                                              <label className="flex flex-col gap-1">
                                                <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Dokumenttyp</span>
                                                <select
                                                  className={TABLE_SELECT_CLASS}
                                                  value={attachmentClassificationSelectValue((attachmentsQuery.data || []).find((x) => x.id === a.id) || a, row)}
                                                  onChange={(e) =>
                                                    patchAttachmentMutation.mutate({
                                                      attachmentId: a.id,
                                                      payload: { extracted_classification: e.target.value },
                                                    })
                                                  }
                                                >
                                                  {attachmentClassificationSelectOptionsForRow(row, (attachmentsQuery.data || []).find((x) => x.id === a.id) || a).map((opt) => (
                                                    <option key={opt.value} value={opt.value}>{opt.label}</option>
                                                  ))}
                                                </select>
                                              </label>
                                              <label className="flex flex-col gap-1">
                                                <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Entity-Typ</span>
                                                <select
                                                  className={TABLE_SELECT_CLASS}
                                                  value={attachmentPreview?.override_entity_kind || attachmentPreview?.entity_kind || row.entity_kind}
                                                  onChange={(e) =>
                                                    patchAttachmentMutation.mutate({
                                                      attachmentId: a.id,
                                                      payload: { override_entity_kind: e.target.value, override_prematch_entity_id: null, override_prematch_label: null },
                                                    })
                                                  }
                                                >
                                                  {ENTITY_OPTIONS.map((opt) => (
                                                    <option key={opt.value} value={opt.value}>{opt.label}</option>
                                                  ))}
                                                </select>
                                              </label>
                                              <label className="flex flex-col gap-1">
                                                <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Gematchte Entität</span>
                                                <select
                                                  className={TABLE_SELECT_CLASS}
                                                  value={attachmentPreview?.override_prematch_entity_id || attachmentPreview?.prematch_entity_id || row.prematch_entity_id || ''}
                                                  onChange={(e) => {
                                                    const option = entityChoices.find((x) => String(x.id) === String(e.target.value))
                                                    patchAttachmentMutation.mutate({
                                                      attachmentId: a.id,
                                                      payload: {
                                                        override_prematch_entity_id: e.target.value || null,
                                                        override_prematch_label: option?.label || null,
                                                      },
                                                    })
                                                  }}
                                                >
                                                  <option value="">- keine -</option>
                                                  {entityChoices.map((opt) => (
                                                    <option key={opt.id} value={opt.id}>{opt.label}</option>
                                                  ))}
                                                </select>
                                              </label>
                                              <label className="flex flex-col gap-1">
                                                <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Matching-Status</span>
                                                <select
                                                  className={TABLE_SELECT_CLASS}
                                                  value={row.matching_status}
                                                  onChange={(e) =>
                                                    patchMutation.mutate({
                                                      id: row.id,
                                                      payload: { matching_status: e.target.value },
                                                    })
                                                  }
                                                >
                                                  {MATCHING_STATUS_OPTIONS.map((opt) => (
                                                    <option key={opt.value} value={opt.value}>{opt.label}</option>
                                                  ))}
                                                </select>
                                              </label>
                                            </div>
                                            {row.entity_kind === 'subunternehmer' && (
                                              <div className="mt-3 rounded border border-border-glow/40 bg-bg-base/30 p-2">
                                                {(() => {
                                                  const contractor = contractorById.get(String(row.prematch_entity_id || ''))
                                                  if (!contractor) {
                                                    return (
                                                      <p className="text-warning">
                                                        Subunternehmerdaten-Prüfung: Kein Subunternehmer gematcht.
                                                      </p>
                                                    )
                                                  }
                                                  const completeness = subcontractorCompleteness(contractor)
                                                  return (
                                                    <>
                                                      <p className="text-text-primary">
                                                        Subunternehmerdaten: {completeness.filled}/{completeness.total} Pflichtfelder gefüllt
                                                      </p>
                                                      {!!completeness.missing.length && (
                                                        <p className="text-warning">
                                                          Fehlend: {completeness.missing.join(', ')}
                                                        </p>
                                                      )}
                                                      {!completeness.missing.length && (
                                                        <p className="text-success">Pflichtfelder sind vollständig.</p>
                                                      )}
                                                    </>
                                                  )
                                                })()}
                                              </div>
                                            )}
                                            <div className="mt-3 rounded border border-border-glow/40 bg-bg-base/30 p-2">
                                              <p className="text-[10px] uppercase tracking-[0.16em] text-text-muted">
                                                Dokument-Metadaten (für Commit in Documents)
                                              </p>
                                              <p className="mt-1 text-[11px] text-text-muted">
                                                Befüllbar: {currentAttachment?.document_fillable_count || 0}/{currentAttachment?.document_fillable_total || 0}
                                              </p>
                                              {currentAttachment?.order_direction || currentAttachment?.order_bucket ? (
                                                <div className="mt-1 flex flex-wrap gap-1">
                                                  {currentAttachment?.order_direction ? (
                                                    <span className="rounded border border-border-glow/50 px-2 py-0.5 text-[10px] uppercase tracking-[0.14em] text-text-primary">
                                                      {currentAttachment.order_direction === 'sent' ? 'Ausgang (→ Subunternehmer)' : 'Eingang (Kunde →)'}
                                                    </span>
                                                  ) : null}
                                                  {currentAttachment?.order_bucket ? (
                                                    <span className="rounded border border-success/50 px-2 py-0.5 text-[10px] uppercase tracking-[0.14em] text-success">
                                                      Ablage: {currentAttachment.order_bucket}
                                                    </span>
                                                  ) : null}
                                                </div>
                                              ) : null}
                                              {currentAttachment?.contract_subtype || currentAttachment?.contract_signature_status || currentAttachment?.contract_bucket ? (
                                                <div className="mt-1 flex flex-wrap gap-1">
                                                  {currentAttachment?.contract_subtype ? (
                                                    <span className="rounded border border-border-glow/50 px-2 py-0.5 text-[10px] uppercase tracking-[0.14em] text-text-primary">
                                                      {CONTRACT_SUBTYPE_LABELS[currentAttachment.contract_subtype] || currentAttachment.contract_subtype}
                                                    </span>
                                                  ) : null}
                                                  {currentAttachment?.contract_signature_status ? (
                                                    <span className={`rounded border px-2 py-0.5 text-[10px] uppercase tracking-[0.14em] ${currentAttachment.contract_signature_status === 'signed' ? 'border-success/50 text-success' : 'border-warning/50 text-warning'}`}>
                                                      {currentAttachment.contract_signature_status === 'signed' ? 'Signiert' : currentAttachment.contract_signature_status === 'unsigned' ? 'Nicht signiert' : 'Signatur unbekannt'}
                                                    </span>
                                                  ) : null}
                                                  {currentAttachment?.contract_bucket ? (
                                                    <span className="rounded border border-success/50 px-2 py-0.5 text-[10px] uppercase tracking-[0.14em] text-success">
                                                      Ablage: {currentAttachment.contract_bucket}
                                                    </span>
                                                  ) : null}
                                                  {currentAttachment?.parent_contract_hint ? (
                                                    <span className="rounded border border-border-glow/50 px-2 py-0.5 text-[10px] uppercase tracking-[0.14em] text-text-muted">
                                                      Nachtrag zu: {currentAttachment.parent_contract_hint}
                                                    </span>
                                                  ) : null}
                                                </div>
                                              ) : null}
                                              {row.existing_document_id_for_type ? (
                                                <p className="mt-1 text-warning">
                                                  Bereits vorhanden: {row.existing_document_id_for_type}
                                                  {row.existing_document_valid_until ? ` (gültig bis ${row.existing_document_valid_until})` : ''}
                                                </p>
                                              ) : (
                                                <p className="mt-1 text-success">Kein vorhandenes Dokument dieses Typs für die gematchte Entität gefunden.</p>
                                              )}
                                              {documentForm?.attachmentId === (currentAttachment?.id || selectedAttachment.id) ? (
                                                <>
                                                  <DocumentFormRenderer
                                                    module={resolveDocumentFormModule(
                                                      documentForm.docTypeCode
                                                      || attachmentClassificationSelectValue((attachmentsQuery.data || []).find((x) => x.id === a.id) || a, row),
                                                    )}
                                                    values={documentForm.values}
                                                    fieldMeta={buildDocumentFieldMeta(currentAttachment)}
                                                    visibleKeys={Object.keys(documentForm.values)}
                                                    onChange={updateDocumentFormValue}
                                                  />
                                                  <div className="mt-3 flex flex-wrap gap-2">
                                                    <button
                                                      type="button"
                                                      className="askb-button-primary px-4 py-2 text-xs uppercase tracking-[0.16em]"
                                                      onClick={submitDocumentForm}
                                                      disabled={applyActionMutation.isPending || upsertAttachmentOrderMutation.isPending || upsertAttachmentContractMutation.isPending}
                                                    >
                                                      Dokumentdaten speichern
                                                    </button>
                                                    <button
                                                      type="button"
                                                      className="rounded border border-border-glow/60 px-4 py-2 text-xs uppercase tracking-[0.16em] text-text-muted"
                                                      onClick={closeClassificationEditor}
                                                    >
                                                      Editor schließen
                                                    </button>
                                                  </div>
                                                </>
                                              ) : (
                                                <button
                                                  type="button"
                                                  className="mt-2 rounded border border-success/60 px-3 py-2 text-xs uppercase tracking-[0.16em] text-success"
                                                  onClick={() => startDocumentForm(row, currentAttachment || selectedAttachment)}
                                                >
                                                  Dokumentdaten bearbeiten
                                                </button>
                                              )}
                                            </div>
                                          </>
                                        )}
                                      </div>
                                    </div>
                                  </div>
                                    )}
                                  </div>
                                  )
                                })}
                                {attachmentsQuery.isSuccess && !attachmentsQuery.data?.length && (
                                  <p className="text-text-muted">Keine Anhänge gefunden.</p>
                                )}
                              </div>
                            </div>
                          )}
                        </td>
                      </tr>
                    )}
                  </Fragment>
                )
              })}
              {!stageRows.length && (
                <tr>
                  <td colSpan={13} className="px-2 py-3 text-sm text-text-muted">
                    Keine Stage-1 Einträge.
                    {stageAllRows.length > 0 && hasClientSideNarrowing
                      ? ' Aktive UI-Filter blenden aktuell alle Zeilen aus.'
                      : ''}
                    {stageAllRows.length > 0 && hasClientSideNarrowing ? (
                      <button
                        type="button"
                        className="ml-2 rounded border border-border-glow/50 px-2 py-1 text-[10px] uppercase tracking-[0.14em] text-text-primary"
                        onClick={() => {
                          setStageViewMode('all')
                          setMatchingStatus('')
                          setAttachmentFilter('')
                        }}
                      >
                        Filter zurücksetzen
                      </button>
                    ) : null}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </section>

      {createEntityForm && (
        <div className="fixed inset-0 z-40 flex items-center justify-center bg-black/70 p-4">
          <section className="askb-card w-full max-w-3xl p-5" onClick={(event) => event.stopPropagation()}>
            <p className="text-xs uppercase tracking-[0.24em] text-text-muted">
              {createEntityModalTitle(createEntityForm.action)}
            </p>
            <div className="mt-3 grid gap-3 md:grid-cols-2">
              {orderedCreateEntityFields(createEntityForm.action).map((key) => {
                const label = CREATE_ENTITY_FIELD_LABELS[key] || key
                const value = createEntityForm.values?.[key] || ''
                if (key === 'customer_id') {
                  return (
                    <label key={key} className="flex flex-col gap-1 md:col-span-2">
                      <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">{label}</span>
                      <select
                        className="askb-input"
                        value={value}
                        onChange={(e) =>
                          setCreateEntityForm((prev) => ({
                            ...prev,
                            values: { ...prev.values, customer_id: e.target.value },
                          }))
                        }
                      >
                        <option value="">— Kunde wählen —</option>
                        {customers.map((customer) => (
                          <option key={customer.id} value={customer.id}>{customer.company_name}</option>
                        ))}
                      </select>
                    </label>
                  )
                }
                if (key === 'supplier_id') {
                  return (
                    <label key={key} className="flex flex-col gap-1 md:col-span-2">
                      <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">{label}</span>
                      <select
                        className="askb-input"
                        value={value}
                        onChange={(e) =>
                          setCreateEntityForm((prev) => ({
                            ...prev,
                            values: { ...prev.values, supplier_id: e.target.value },
                          }))
                        }
                      >
                        <option value="">— Lieferant wählen —</option>
                        {suppliers.map((supplier) => (
                          <option key={supplier.id} value={supplier.id}>{supplier.name}</option>
                        ))}
                      </select>
                    </label>
                  )
                }
                if (key === 'contractor_id') {
                  return (
                    <label key={key} className="flex flex-col gap-1 md:col-span-2">
                      <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">{label}</span>
                      <select
                        className="askb-input"
                        value={value}
                        onChange={(e) =>
                          setCreateEntityForm((prev) => ({
                            ...prev,
                            values: { ...prev.values, contractor_id: e.target.value },
                          }))
                        }
                      >
                        <option value="">— Subunternehmer wählen —</option>
                        {contractors.map((contractor) => (
                          <option key={contractor.id} value={contractor.id}>
                            {`${contractor.contractor_name} ${contractor.contractor_first_name || ''}`.trim()}
                            {contractor.contractor_company ? ` (${contractor.contractor_company})` : ''}
                          </option>
                        ))}
                      </select>
                    </label>
                  )
                }
                return (
                  <label key={key} className="flex flex-col gap-1">
                    <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">{label}</span>
                    <input
                      className="askb-input"
                      value={value}
                      onChange={(e) =>
                        setCreateEntityForm((prev) => ({
                          ...prev,
                          values: { ...prev.values, [key]: e.target.value },
                        }))
                      }
                    />
                  </label>
                )
              })}
            </div>
            <div className="mt-4 flex gap-2">
              <button type="button" className="askb-button-primary px-4 py-2 text-xs uppercase tracking-[0.16em]" onClick={submitCreateEntityForm}>
                Übernehmen
              </button>
              <button type="button" className="rounded border border-border-glow/60 px-4 py-2 text-xs uppercase tracking-[0.16em] text-text-muted" onClick={() => setCreateEntityForm(null)}>
                Abbrechen
              </button>
            </div>
          </section>
        </div>
      )}

      {commitProgress?.open && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4">
          <div className="w-full max-w-xl rounded border border-border-glow/60 bg-bg-elevated p-5 shadow-xl">
            <p className="text-xs uppercase tracking-[0.24em] text-text-muted">Stapelcommit-Verlauf</p>
            <p className="mt-2 text-sm text-text-primary">
              {commitProgress.done}/{commitProgress.total} verarbeitet
              {commitProgress.failed ? ` · ${commitProgress.failed} Fehler` : ''}
              {commitProgress.duplicates ? ` · ${commitProgress.duplicates} Duplikate` : ''}
            </p>
            <div className="mt-3 h-2 overflow-hidden rounded bg-bg-base/50">
              <div
                className="h-full bg-accent transition-all duration-300"
                style={{
                  width: `${commitProgress.total ? Math.round((commitProgress.done / commitProgress.total) * 100) : 0}%`,
                }}
              />
            </div>
            <ul className="mt-4 max-h-72 space-y-2 overflow-auto text-xs">
              {commitProgress.items.map((item) => (
                <li
                  key={item.stageItemId}
                  className="rounded border border-border-glow/40 bg-bg-base/30 px-3 py-2"
                >
                  <div className="flex items-start justify-between gap-2">
                    <span className="text-text-primary">{clip(item.subject, 64)}</span>
                    <span
                      className={
                        item.status === 'committed'
                          ? 'text-success'
                          : item.status === 'duplicate_skipped'
                            ? 'text-warning'
                            : item.status === 'failed'
                              ? 'text-danger'
                              : item.status === 'running'
                                ? 'text-accent'
                                : 'text-text-muted'
                      }
                    >
                      {item.status === 'pending'
                        ? 'wartend'
                        : item.status === 'running'
                          ? 'läuft'
                          : item.status === 'committed'
                            ? 'committed'
                            : item.status === 'duplicate_skipped'
                              ? 'Duplikat'
                              : item.status === 'failed'
                                ? 'Fehler'
                                : item.status}
                    </span>
                  </div>
                  {item.message && <p className="mt-1 text-[11px] text-text-muted">{item.message}</p>}
                </li>
              ))}
            </ul>
            <div className="mt-4 flex justify-end">
              <button
                type="button"
                className="rounded border border-border-glow/60 px-4 py-2 text-xs uppercase tracking-[0.16em] text-text-muted hover:text-text-primary"
                onClick={closeCommitProgress}
                disabled={commitInFlight}
              >
                {commitInFlight ? 'Commit läuft …' : 'Schließen'}
              </button>
            </div>
          </div>
        </div>
      )}

      <ReclassifyDialog
        open={Boolean(reclassifyDialog)}
        onClose={() => setReclassifyDialog(null)}
        scope={reclassifyDialog?.scope || 'stage-attachment'}
        targetId={reclassifyDialog?.targetId || ''}
        initialDocumentTypeCode={reclassifyDialog?.documentTypeCode || ''}
        initialEntityKind={reclassifyDialog?.entityKind || 'unknown'}
        initialPrematchEntityId={reclassifyDialog?.prematchEntityId || ''}
        initialPrematchLabel={reclassifyDialog?.prematchLabel || ''}
        onApplied={() => {
          if (expandedId) {
            qc.invalidateQueries({ queryKey: ['email-stage-attachments', expandedId] })
            qc.invalidateQueries({ queryKey: ['email-stage-item-hydration', expandedId] })
          }
          invalidateRunLiveQueries()
          // Force the inline classification editor to rebuild from the refetched (reclassified)
          // prefill: clearing the open form for the reclassified attachment makes the sync effect
          // re-run buildDocumentFormValues with fresh data, even when the doc type is unchanged
          // (same formKey). Only fires on explicit reclassify-apply, so it never clobbers edits
          // during normal live polling.
          const reclassifiedId = reclassifyDialog?.targetId
          if (reclassifiedId) {
            const matchesForm = (f) => f && String(f.attachmentId) === String(reclassifiedId)
            setDocumentForm((f) => (matchesForm(f) ? null : f))
            setInvoiceForm((f) => (matchesForm(f) ? null : f))
            setInvoiceAttachmentForm((f) => (matchesForm(f) ? null : f))
          }
        }}
      />

    </div>
  )
}
