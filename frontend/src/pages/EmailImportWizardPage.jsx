import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { authApi, contractorsApi, customersApi, documentsApi, emailStageApi, mandantsApi, suppliersApi } from '../lib/api'

const ENTITY_OPTIONS = [
  { value: 'unknown', label: 'Unbekannt' },
  { value: 'subunternehmer', label: 'Subunternehmer' },
  { value: 'kunde', label: 'Kunde' },
  { value: 'mandant', label: 'Mandant' },
  { value: 'lieferant', label: 'Lieferant' },
]
const MATCHING_STATUS_OPTIONS = [
  { value: 'needs_review', label: 'Pruefen' },
  { value: 'matched', label: 'Gematcht' },
  { value: 'unmatched', label: 'Offen' },
]
const UI_REVISION = 'email-stage-recovery-r2'
const BATCH_MAX = 50
const TABLE_SELECT_CLASS =
  'w-full rounded border border-border-glow/70 bg-bg-base/70 px-1.5 py-1 text-[10px] text-text-primary outline-none'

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

function actionButtonsForClassification(classification) {
  if (classification === 'subcontractor_timesheet' || classification === 'stundenzettel_subunternehmer') {
    return ['link_entity', 'create_subunternehmer']
  }
  if (classification === 'other_proof' || classification === 'scheine_subunternehmer') {
    return ['mark_schein_processed', 'link_entity', 'create_subunternehmer']
  }
  if (classification === 'subcontractor_invoice' || classification === 'eingangsrechnung_subunternehmer') {
    return ['create_eingangsrechnung', 'link_entity', 'create_subunternehmer', 'create_lieferant']
  }
  if (classification === 'supplier_invoice' || classification === 'eingangsrechnung_lieferant') {
    return ['link_entity', 'create_lieferant']
  }
  if (classification === 'mahnungseingang') {
    return ['mark_mahnung', 'link_entity']
  }
  if (classification === 'customer_timesheet' || classification === 'stundenabrechnung_kunde') {
    return ['link_entity', 'create_kunde', 'create_mandant', 'create_kundenkontakt']
  }
  if (classification === 'purchase_order' || classification === 'bestellung_kunde') {
    return ['link_entity', 'create_kunde', 'create_mandant', 'create_kundenkontakt']
  }
  if (classification === 'contract') {
    return ['link_entity', 'create_kunde', 'create_mandant', 'create_lieferant', 'create_kundenkontakt']
  }
  return ['link_entity', 'create_subunternehmer', 'create_kunde', 'create_mandant', 'create_lieferant']
}

function isInvoiceClassification(classification, targetTable) {
  const target = String(targetTable || '').trim().toLowerCase()
  if (target === 'documents_invoices') return true
  const key = String(classification || '').trim().toLowerCase()
  return key.includes('invoice') || key.includes('eingangsrechnung')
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
  if (isImage) return 'image'
  if (isPdf) return 'pdf'
  return 'other'
}

function isSpreadsheetAttachment(attachment) {
  const name = (attachment?.attachment_name || '').toLowerCase()
  const mime = (attachment?.mime_type || '').toLowerCase()
  return name.endsWith('.xls') || name.endsWith('.xlsx') || mime.includes('spreadsheet') || mime.includes('excel')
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

function liveCheckStatusClass(status) {
  if (status === 'done') return 'text-success'
  if (status === 'running') return 'text-warning'
  if (status === 'failed') return 'text-danger'
  if (status === 'skipped') return 'text-text-muted'
  return 'text-text-muted'
}

function invoiceFieldStatusClass(state) {
  if (state === 'filled') return 'rounded px-1.5 py-0.5 text-[10px] bg-success/20 text-success'
  if (state === 'invalid') return 'rounded px-1.5 py-0.5 text-[10px] bg-danger/20 text-danger'
  if (state === 'needs_review') return 'rounded px-1.5 py-0.5 text-[10px] bg-warning/20 text-warning'
  return 'rounded px-1.5 py-0.5 text-[10px] bg-bg-base/40 text-text-muted'
}

const STRICT_FINALIZE_FIELDS = [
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
  'value_euro',
  'value_net_euro',
  'value_gross_euro',
  'tax_exchange',
]

export function EmailImportWizardPage() {
  const qc = useQueryClient()
  const [q, setQ] = useState('')
  const [classificationType, setClassificationType] = useState('')
  const [entityKind, setEntityKind] = useState('')
  const [matchingStatus, setMatchingStatus] = useState('')
  const [sourceFolderId, setSourceFolderId] = useState('')
  const [runFilter, setRunFilter] = useState('')
  const [includeProcessed, setIncludeProcessed] = useState(false)
  const [runSessionActive, setRunSessionActive] = useState(false)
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
  const [expandedId, setExpandedId] = useState(null)
  const [selectedIds, setSelectedIds] = useState(() => new Set())
  const [confirmOnlyReady, setConfirmOnlyReady] = useState(true)
  const [confirmMinScore, setConfirmMinScore] = useState('0.85')
  const [allowManualWithoutOcr, setAllowManualWithoutOcr] = useState(false)
  const [selectedAttachment, setSelectedAttachment] = useState(null)
  const [activeAnalyzeAttachmentId, setActiveAnalyzeAttachmentId] = useState(null)
  const [createEntityForm, setCreateEntityForm] = useState(null)
  const [invoiceForm, setInvoiceForm] = useState(null)
  const [documentForm, setDocumentForm] = useState(null)
  const [confirmErrorById, setConfirmErrorById] = useState({})
  const [runId, setRunId] = useState(null)
  const autoAnalyzedIdsRef = useRef(new Set())
  const effectiveRunFilter = runId || runFilter
  const stageRunId = runId

  const contractorsQuery = useQuery({
    queryKey: ['contractors-for-email-prematch'],
    queryFn: contractorsApi.list,
  })
  const customersQuery = useQuery({
    queryKey: ['customers-for-email-prematch'],
    queryFn: () => customersApi.list({}),
  })
  const mandantsQuery = useQuery({
    queryKey: ['mandants-for-email-prematch'],
    queryFn: () => mandantsApi.list({}),
  })
  const suppliersQuery = useQuery({
    queryKey: ['suppliers-for-email-prematch'],
    queryFn: () => suppliersApi.list({}),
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
  const liveReadTestMutation = useMutation({
    mutationFn: () => emailStageApi.liveReadTest({ top: 25 }),
    onSuccess: (data) =>
      setNotice(
        `Live-Test: ${data.messages_read} Mails in ${data.duration_ms}ms gelesen (mit Anhängen: ${data.with_attachments})`,
      ),
    onError: (err) => setNotice(`Live-Test Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`),
  })

  const startRunMutation = useMutation({
    mutationFn: () => emailStageApi.startRun({ mode: 'full', top: 50, reset_stage: true }),
    onSuccess: (data) => {
      setRunId(data.id)
      setRunSessionActive(true)
      setNotice(`Full-Scan gestartet: Run ${data.id}`)
    },
    onError: async (err) => {
      const detail = err?.response?.data?.detail || err?.message || 'unbekannt'
      setNotice(`Start Fehler: ${detail}`)
      if (err?.response?.status === 409) {
        try {
          const active = await emailStageApi.activeRun()
          if (active?.id) {
            setRunId(active.id)
            setRunSessionActive(true)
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
  useEffect(() => {
    let cancelled = false
    ;(async () => {
      if (runId) return
      try {
        const active = await emailStageApi.activeRun()
        if (cancelled) return
        if (active?.id && active?.status === 'running') {
          setRunId(active.id)
          setRunSessionActive(true)
        }
      } catch {}
    })()
    return () => {
      cancelled = true
    }
  }, [runId])
  const runProgressQuery = useQuery({
    queryKey: ['email-stage-run-progress', runId],
    queryFn: () => emailStageApi.getRunProgress(runId),
    enabled: Boolean(runId),
    refetchInterval: runQuery.data?.status === 'running' ? 2500 : false,
  })
  const runLiveLogQuery = useQuery({
    queryKey: ['email-stage-run-live-log', runId],
    queryFn: () => emailStageApi.getRunLiveLog(runId),
    enabled: Boolean(runId),
    refetchInterval: runQuery.data?.status === 'running' ? 1500 : 4000,
  })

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

  const reconciliationQuery = useQuery({
    queryKey: ['email-stage-reconciliation'],
    queryFn: () => emailStageApi.reconciliation({ top: 200 }),
    refetchInterval: runQuery.data?.status === 'running' ? 5000 : false,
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
    refetchInterval: 8000,
  })
  const timesheetConceptQuery = useQuery({
    queryKey: ['email-stage-timesheet-concept'],
    queryFn: emailStageApi.timesheetDomainConcept,
  })

  const listQuery = useQuery({
    queryKey: ['email-stage-items', runSessionActive, q, classificationType, entityKind, matchingStatus, sourceFolderId, stageRunId, includeProcessed],
    queryFn: () => {
      if (!runSessionActive || !stageRunId) {
        return Promise.resolve({ total: 0, items: [] })
      }
      return emailStageApi.listItems({
        q: q || undefined,
        classification_type: classificationType || undefined,
        entity_kind: entityKind || undefined,
        matching_status: matchingStatus || undefined,
        source_folder_id: sourceFolderId || undefined,
        run_id: stageRunId || undefined,
        include_processed: includeProcessed || undefined,
        limit: 300,
        offset: 0,
      })
    },
    refetchInterval: runQuery.data?.status === 'running' ? 4000 : false,
  })

  const attachmentsQuery = useQuery({
    queryKey: ['email-stage-attachments', expandedId],
    queryFn: () => emailStageApi.listAttachments(expandedId),
    enabled: Boolean(expandedId),
    retry: 3,
    retryDelay: (attempt) => Math.min(4000, 800 * (attempt + 1)),
    refetchInterval: runQuery.data?.status === 'running' ? 3500 : false,
    onSuccess: (rows) => {
      if (!expandedId || !rows?.length) return
      setSelectedAttachment((prev) => (prev?.id === rows[0].id ? prev : rows[0]))
    },
  })

  const archiveQuery = useQuery({
    queryKey: ['email-stage-archive', effectiveRunFilter],
    queryFn: () =>
      emailStageApi.listArchive({
        run_id: effectiveRunFilter || undefined,
        limit: 100,
      }),
  })

  const patchMutation = useMutation({
    mutationFn: ({ id, payload }) => emailStageApi.patchItem(id, payload),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['email-stage-items'] })
    },
    onError: (err) =>
      setNotice(`Update Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`),
  })

  const researchQuery = useQuery({
    queryKey: ['email-stage-research', expandedId],
    queryFn: () => emailStageApi.crossResearch(expandedId),
    enabled: Boolean(expandedId),
  })

  const actionEventsQuery = useQuery({
    queryKey: ['email-stage-action-events', expandedId],
    queryFn: () => emailStageApi.actionEvents(expandedId),
    enabled: Boolean(expandedId),
  })

  const applyActionMutation = useMutation({
    mutationFn: ({ id, action_type, payload }) => emailStageApi.applyAction(id, { action_type, payload }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['email-stage-items'] })
      qc.invalidateQueries({ queryKey: ['email-stage-archive'] })
      qc.invalidateQueries({ queryKey: ['email-stage-research', expandedId] })
      qc.invalidateQueries({ queryKey: ['email-stage-action-events', expandedId] })
      qc.invalidateQueries({ queryKey: ['email-stage-attachments', expandedId] })
    },
    onError: (err) => setNotice(`Übernahme Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`),
  })

  const confirmMutation = useMutation({
    mutationFn: ({ id, payload }) => emailStageApi.confirmItem(id, payload),
    onSuccess: (_, vars) => {
      if (vars?.id) {
        setConfirmErrorById((prev) => {
          const next = { ...prev }
          delete next[vars.id]
          return next
        })
      }
      qc.invalidateQueries({ queryKey: ['email-stage-items'] })
      qc.invalidateQueries({ queryKey: ['email-stage-archive'] })
      qc.invalidateQueries({ queryKey: ['email-stage-action-events', expandedId] })
      setNotice('Eintrag bestätigt.')
    },
    onError: (err, vars) => {
      const detail = formatApiDetail(err?.response?.data?.detail || err?.message || 'unbekannt')
      if (vars?.id) {
        setConfirmErrorById((prev) => ({ ...prev, [vars.id]: detail }))
      }
      setNotice(`Bestätigung blockiert: ${detail}`)
    },
  })

  const batchConfirmMutation = useMutation({
    mutationFn: (payload) => emailStageApi.confirmBatch(payload),
    onSuccess: (data) => {
      const failedMap = {}
      ;(data?.chunks || []).forEach((chunk) => {
        Object.entries(chunk?.failed_reasons || {}).forEach(([itemId, reason]) => {
          failedMap[itemId] = formatApiDetail(reason)
        })
      })
      setConfirmErrorById((prev) => {
        const next = { ...prev }
        selectedIds.forEach((id) => {
          const key = String(id)
          if (!failedMap[key]) delete next[key]
        })
        Object.entries(failedMap).forEach(([itemId, reason]) => {
          next[itemId] = reason
        })
        return next
      })
      const reasonLines = (data?.chunks || [])
        .flatMap((chunk) => Object.entries(chunk?.failed_reasons || {}))
        .slice(0, 3)
        .map(([itemId, reason]) => `${itemId}: ${reason}`)
      setNotice(
        `Batch-Bestätigung: ${data.total_processed}/${data.total_requested} bestätigt, ${data.total_failed} Fehler, ${data.total_skipped} übersprungen${reasonLines.length ? ` | ${reasonLines.join(' ; ')}` : ''}`,
      )
      qc.invalidateQueries({ queryKey: ['email-stage-items'] })
      qc.invalidateQueries({ queryKey: ['email-stage-archive'] })
      qc.invalidateQueries({ queryKey: ['email-stage-kpis'] })
      setSelectedIds(new Set())
    },
    onError: (err) => setNotice(`Batch-Bestätigung Fehler: ${formatApiDetail(err?.response?.data?.detail || err?.message || 'unbekannt')}`),
  })

  const enrichMutation = useMutation({
    mutationFn: () => emailStageApi.enrichAttachments({ limit: 500 }),
    onSuccess: (data) => {
      setNotice(`Enrichment fertig: ${data.processed} verarbeitet, ${data.failed} Fehler, ${data.remaining} offen`)
      qc.invalidateQueries({ queryKey: ['email-stage-items'] })
      qc.invalidateQueries({ queryKey: ['email-stage-kpis'] })
    },
    onError: (err) => setNotice(`Enrichment Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`),
  })

  const analyzeAttachmentMutation = useMutation({
    mutationFn: ({ attachmentId, force = false }) => emailStageApi.analyzeAttachment(attachmentId, { force }),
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
      qc.invalidateQueries({ queryKey: ['email-stage-items'] })
      qc.invalidateQueries({ queryKey: ['email-stage-research', expandedId] })
    },
    onError: (err) => {
      setNotice(`OCR/Analyse Fehler: ${formatApiDetail(err?.response?.data?.detail || err?.message || 'unbekannt')}`)
    },
    onSettled: () => {
      setActiveAnalyzeAttachmentId(null)
    },
  })

  const bulkReclassificationMutation = useMutation({
    mutationFn: () => emailStageApi.runReclassification({ limit: 300, only_staged: true }),
    onSuccess: (data) => {
      setNotice(`Bulk-Reklassifizierung: ${data.processed} verarbeitet, ${data.failed} Fehler, ${data.remaining} offen`)
      qc.invalidateQueries({ queryKey: ['email-stage-items'] })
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
      qc.invalidateQueries({ queryKey: ['email-stage-items'] })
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
      qc.invalidateQueries({ queryKey: ['email-stage-items'] })
      qc.invalidateQueries({ queryKey: ['email-stage-attachments'] })
      qc.invalidateQueries({ queryKey: ['email-stage-reconciliation'] })
    },
    onError: (err) => setNotice(`Repair Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`),
  })

  const batchCommitMutation = useMutation({
    mutationFn: (payload) => emailStageApi.commitBatch(payload),
    onSuccess: (data) => {
      setCommitResult(data)
      setNotice(`Batch-Commit (strikt): ${data.total_processed}/${data.total_requested} verarbeitet, ${data.total_failed} Fehler`)
      qc.invalidateQueries({ queryKey: ['email-stage-items'] })
      qc.invalidateQueries({ queryKey: ['email-stage-archive'] })
      qc.invalidateQueries({ queryKey: ['email-stage-kpis'] })
    },
    onError: (err) => setNotice(`Batch-Commit Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`),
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

  const blobQuery = useQuery({
    queryKey: ['mail-stage-attachment-blob', selectedAttachment?.id],
    enabled: Boolean(selectedAttachment?.id),
    queryFn: async () => {
      try {
        const { blob } = await emailStageApi.attachmentFileBlob(selectedAttachment.id)
        return URL.createObjectURL(blob)
      } catch (err) {
        if (err?.response?.status === 401) {
          await authApi.refresh()
          const { blob } = await emailStageApi.attachmentFileBlob(selectedAttachment.id)
          return URL.createObjectURL(blob)
        }
        throw err
      }
    },
    staleTime: 10 * 60 * 1000,
    gcTime: 20 * 60 * 1000,
    retry: (failureCount, err) => {
      if (err?.response?.status === 401) return false
      return failureCount < 2
    },
  })

  const downloadAttachmentMutation = useMutation({
    mutationFn: async ({ id, filename }) => {
      try {
        await emailStageApi.downloadAttachmentFile(id, filename)
      } catch (err) {
        if (err?.response?.status === 401) {
          await authApi.refresh()
          await emailStageApi.downloadAttachmentFile(id, filename)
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
    const value = blobQuery.data
    return () => {
      if (value) URL.revokeObjectURL(value)
    }
  }, [blobQuery.data])

  useEffect(() => {
    if (!selectedAttachment) return undefined
    const onKeyDown = (event) => {
      if (event.key === 'Escape') setSelectedAttachment(null)
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [selectedAttachment])

  const items = runSessionActive && stageRunId ? listQuery.data?.items || [] : []
  const documentTypes = documentTypesQuery.data || []
  const classificationOptions = useMemo(() => {
    const byValue = new Map()
    for (const docType of documentTypes) {
      const value = String(docType.code || '').trim()
      if (!value || byValue.has(value)) continue
      byValue.set(value, {
        value,
        label: docType.label_de || value,
      })
    }
    return [...byValue.values()]
  }, [documentTypes])
  const contractors = contractorsQuery.data || []
  const customers = customersQuery.data || []
  const mandants = mandantsQuery.data || []
  const suppliers = suppliersQuery.data || []
  const entityOptionsByKind = useMemo(() => {
    return {
      subunternehmer: contractors.map((c) => ({ id: c.id, label: `${c.contractor_name} ${c.contractor_first_name || ''}`.trim() })),
      kunde: customers.map((c) => ({ id: c.id, label: c.company_name })),
      mandant: mandants.map((m) => ({ id: m.id, label: m.company_name })),
      lieferant: suppliers.map((s) => ({ id: s.id, label: s.name })),
      unknown: [],
    }
  }, [contractors, customers, mandants, suppliers])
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
  const recon = reconciliationQuery.data
  const cronState = cronStateQuery.data
  const kpis = kpiQuery.data
  const tracking = trackingQuery.data
  const timesheetConcept = timesheetConceptQuery.data
  const visibleIds = useMemo(() => items.map((row) => row.id), [items])
  const selectedCount = useMemo(
    () => visibleIds.filter((id) => selectedIds.has(id)).length,
    [visibleIds, selectedIds],
  )
  const allVisibleSelected = visibleIds.length > 0 && selectedCount === visibleIds.length
  const upsertPct = phaseProgressPercent(runProgress?.phases?.upsert)
  const ocrPct = phaseProgressPercent(runProgress?.phases?.ocr)
  const matchingPct = phaseProgressPercent(runProgress?.phases?.matching)
  const persistPct = phaseProgressPercent(runProgress?.phases?.persist)
  const liveItems = runLiveLog?.items || []
  const liveMailByMessageId = useMemo(() => {
    const map = new Map()
    for (const mail of liveItems) {
      if (mail?.message_id) map.set(String(mail.message_id), mail)
    }
    return map
  }, [liveItems])

  const confirmPayload = useMemo(() => {
    const parsed = Number(confirmMinScore)
    const minMatchingScore = Number.isFinite(parsed) && parsed >= 0 && parsed <= 1 ? parsed : null
    return {
      only_ready: confirmOnlyReady,
      min_matching_score: minMatchingScore,
      allow_manual_without_ocr: allowManualWithoutOcr,
    }
  }, [confirmMinScore, confirmOnlyReady, allowManualWithoutOcr])

  const archiveItems = archiveQuery.data?.items || []
  const currentAttachment = useMemo(() => {
    if (!selectedAttachment) return null
    const match = (attachmentsQuery.data || []).find((a) => a.id === selectedAttachment.id)
    return match || selectedAttachment
  }, [selectedAttachment, attachmentsQuery.data])

  useEffect(() => {
    if (expandedId == null) return
    if (bulkReclassificationMutation.isPending || enrichMutation.isPending) return
    const rows = attachmentsQuery.data || []
    if (!rows.length) return

    // Auto-trigger OCR/analyze only when OCR is not finished or text is empty.
    // Do not re-run OCR endlessly for low-filled rows that already have text.
    for (const att of rows) {
      const lowInvoiceFill = Number(att.invoice_fillable_count || 0) < 8
      const duplicateResolved = Boolean(
        att.is_duplicate &&
        att.existing_document_id &&
        !lowInvoiceFill &&
        att.ocr_status === 'done' &&
        !att.text_is_empty,
      )
      if (duplicateResolved) continue
      const shouldAnalyze = att.ocr_status !== 'done' || att.text_is_empty
      const shouldWarnLowFillOnly = att.ocr_status === 'done' && !att.text_is_empty && lowInvoiceFill
      if (shouldWarnLowFillOnly) continue
      if (!shouldAnalyze || autoAnalyzedIdsRef.current.has(att.id)) continue
      autoAnalyzedIdsRef.current.add(att.id)
      analyzeAttachmentMutation.mutate({ attachmentId: att.id, force: true })
    }
  }, [expandedId, attachmentsQuery.data, analyzeAttachmentMutation, bulkReclassificationMutation.isPending, enrichMutation.isPending])

  useEffect(() => {
    if (!selectedAttachment?.id) return
    if (bulkReclassificationMutation.isPending || enrichMutation.isPending) return
    if (selectedAttachment.ocr_status === 'done' && !selectedAttachment.text_is_empty) return
    analyzeAttachmentMutation.mutate({ attachmentId: selectedAttachment.id, force: false })
  }, [selectedAttachment?.id, analyzeAttachmentMutation, bulkReclassificationMutation.isPending, enrichMutation.isPending])

  function openCreateForm(row, action, suggestion = {}) {
    const fallbackName = row.sender_name || row.prematch_label || ''
    const [first, ...rest] = String(fallbackName).trim().split(/\s+/)
    const senderfirstname = suggestion.sender_firstname || (rest.length ? first : '')
    const sendername = suggestion.sender_name || (rest.length ? rest.join(' ') : fallbackName)
    setCreateEntityForm({
      rowId: row.id,
      action,
      values: {
        sendername: sendername || '',
        senderfirstname: senderfirstname || '',
        sendercompany: suggestion.sender_company || '',
        senderstreet: suggestion.sender_street || '',
        senderhausnr: suggestion.sender_hausnr || '',
        senderplz: suggestion.sender_plz || '',
        sendercity: suggestion.sender_city || '',
        sendercountry: suggestion.sender_country || 'Deutschland',
        senderemail: suggestion.sender_email || row.sender_email || '',
        customer_id: row.entity_kind === 'kunde' || row.entity_kind === 'mandant' ? row.prematch_entity_id || '' : '',
        first_name: senderfirstname || '',
        last_name: sendername || fallbackName || '',
      },
    })
  }

  function submitCreateEntityForm() {
    if (!createEntityForm) return
    const row = items.find((it) => it.id === createEntityForm.rowId)
    if (!row) return
    const v = createEntityForm.values
    if (createEntityForm.action === 'create_kundenkontakt') {
      const customerId = String(v.customer_id || row.prematch_entity_id || '').trim()
      const lastName = String(v.last_name || v.sendername || row.sender_name || '').trim()
      if (!customerId || !lastName) {
        setNotice('Für create_kundenkontakt sind customer_id und last_name erforderlich.')
        return
      }
      applyActionMutation.mutate({
        id: row.id,
        action_type: createEntityForm.action,
        payload: {
          customer_id: customerId,
          first_name: String(v.first_name || v.senderfirstname || '').trim() || null,
          last_name: lastName,
          email: v.senderemail || row.sender_email || '',
          phone: '',
          position: '',
          notes: `source=mail_stage row=${row.id}`,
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
          contractor_name: v.sendername || row.sender_name || 'Unbekannt',
          contractor_first_name: v.senderfirstname || '',
          contractor_email: v.senderemail || row.sender_email || '',
          contractor_street: v.senderstreet || '',
          contractor_house_number: v.senderhausnr || '',
          contractor_postal_code: v.senderplz || '',
          contractor_city: v.sendercity || '',
          contractor_country: v.sendercountry || 'Deutschland',
          company_name: v.sendercompany || v.sendername || row.sender_name || 'Neue Firma',
          name: v.sendercompany || v.sendername || row.sender_name || 'Neuer Lieferant',
          email: v.senderemail || row.sender_email || '',
          notes: `source=mail_stage row=${row.id}`,
        },
      })
    }
    setCreateEntityForm(null)
  }

  function startInvoiceForm(row, attachment, suggestion = {}) {
    const senderType =
      row?.entity_kind === 'lieferant'
        ? 'lieferant'
        : row?.entity_kind === 'kunde' || row?.entity_kind === 'mandant'
          ? 'kunde'
          : 'subunternehmer'
    setInvoiceForm({
      attachmentId: attachment.id,
      values: {
        sender_type: senderType,
        sender_reference_id: row?.prematch_entity_id || '',
        invoice_type: 'incoming',
        paid_status: 'open',
        classification_status: 'not_finalized',
        invoice_nr: suggestion.invoice_nr || '',
        value_euro: suggestion.value_euro || '',
        value_net_euro: suggestion.value_net_euro || '',
        value_vat_euro: suggestion.value_vat_euro || '',
        value_gross_euro: suggestion.value_gross_euro || '',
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

  function submitInvoiceForm(options = {}) {
    if (!invoiceForm) return
    const mode = options.mode || 'save'
    const payload = {
      ...invoiceForm.values,
      classification_status: mode === 'finalize' ? 'finalized' : invoiceForm.values.classification_status || 'not_finalized',
    }
    if (mode === 'finalize') {
      const missing = STRICT_FINALIZE_FIELDS.filter((k) => !String(payload[k] ?? '').trim())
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
    const prefill = attachment?.document_prefill || {}
    setDocumentForm({
      rowId: row.id,
      attachmentId: attachment.id,
      values: {
        document_number: prefill.document_number || '',
        issuer_name: prefill.issuer_name || '',
        issue_date: prefill.issue_date || '',
        valid_from: prefill.valid_from || '',
        valid_until: prefill.valid_until || '',
        notes: prefill.notes || '',
      },
    })
  }

  function submitDocumentForm() {
    if (!documentForm) return
    const row = items.find((it) => it.id === documentForm.rowId)
    if (!row) return
    applyActionMutation.mutate({
      id: row.id,
      action_type: 'upsert_document_metadata',
      payload: {
        attachment_id: documentForm.attachmentId,
        ...documentForm.values,
      },
    })
    setNotice('Dokument-Metadaten gespeichert.')
  }

  async function openClassificationEditor(row, attachment) {
    let freshAttachment = attachment
    try {
      const needsForcedAnalyze = isInvoiceClassification(row.classification_type, row.classification_target_table) && (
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
    if (isInvoiceClassification(row.classification_type, row.classification_target_table)) {
      setDocumentForm(null)
      startInvoiceForm(row, freshAttachment, {
        ...(researchQuery.data?.takeover_suggestion || {}),
        ...(freshAttachment?.invoice_prefill || {}),
      })
    } else {
      setInvoiceForm(null)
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
            className="rounded border border-accent-soft/70 px-4 py-2 text-xs uppercase tracking-[0.18em] text-accent-soft"
            onClick={() => liveReadTestMutation.mutate()}
            disabled={liveReadTestMutation.isPending}
          >
            {liveReadTestMutation.isPending ? 'Test läuft …' : 'Live-Test Mail-Read'}
          </button>
          <button
            type="button"
            className="askb-button-primary px-4 py-2 text-xs uppercase tracking-[0.18em]"
            onClick={() => startRunMutation.mutate()}
            disabled={startRunMutation.isPending || run?.status === 'running'}
          >
            {startRunMutation.isPending ? 'Startet …' : 'Full-Scan starten'}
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
            className="rounded border border-success/70 bg-success/10 px-4 py-2 text-xs uppercase tracking-[0.18em] text-success"
            onClick={() => {
              const selected = visibleIds.filter((id) => selectedIds.has(id))
              if (selected.length > BATCH_MAX) {
                setNotice(`Maximal ${BATCH_MAX} Mails pro Batch erlaubt.`)
                return
              }
              batchConfirmMutation.mutate({
                item_ids: selected,
                batch_size: BATCH_MAX,
                ...confirmPayload,
              })
            }}
            disabled={!selectedCount || batchConfirmMutation.isPending}
          >
            {batchConfirmMutation.isPending ? 'Bestätigt …' : `Batch-Bestätigen (${selectedCount})`}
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
              batchCommitMutation.mutate({
                item_ids: selected,
                batch_size: BATCH_MAX,
                only_ready: true,
              })
            }}
            disabled={!selectedCount || batchCommitMutation.isPending}
          >
            {batchCommitMutation.isPending ? 'Commit läuft …' : `Batch-Commit (${selectedCount})`}
          </button>
        </div>
        <div className="mt-3 flex flex-wrap items-center gap-4 text-xs text-text-muted">
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={confirmOnlyReady}
              onChange={(e) => setConfirmOnlyReady(e.target.checked)}
            />
            Nur ready-Klassifizierungen
          </label>
          <label className="flex items-center gap-2">
            Min. Match-Score
            <input
              className="w-20 rounded border border-border-glow/60 bg-bg-base/70 px-2 py-1 text-[11px] text-text-primary outline-none"
              value={confirmMinScore}
              onChange={(e) => setConfirmMinScore(e.target.value)}
              placeholder="0.85"
            />
          </label>
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={allowManualWithoutOcr}
              onChange={(e) => setAllowManualWithoutOcr(e.target.checked)}
            />
            OCR-Blocker manuell übersteuern
          </label>
          <span className="text-warning">Maximal {BATCH_MAX} ausgewählte Einträge pro Batch.</span>
        </div>

        {run && (
          <div className="mt-4 grid gap-2 rounded border border-border-glow/40 bg-bg-base/30 p-3 text-xs text-text-muted md:grid-cols-3">
            <p>Status: <span className="text-text-primary">{run.status}</span></p>
            <p>Gesehen: <span className="text-text-primary">{run.total_messages_seen}</span></p>
            <p>Mit Anhang: <span className="text-text-primary">{run.total_messages_with_attachments}</span></p>
            <p>Verbleibend (Schätzung): <span className="text-text-primary">{Math.max(0, run.total_messages_with_attachments - run.total_inserted - run.total_already_present)}</span></p>
            <p>Neu: <span className="text-success">{run.total_inserted}</span></p>
            <p>Bereits da: <span className="text-text-primary">{run.total_already_present}</span></p>
            <p>Fehler: <span className="text-warning">{run.total_failed}</span></p>
            <p>Ordner verarbeitet: <span className="text-text-primary">{run.processed_folders}/{run.total_folders}</span></p>
            <p className="md:col-span-3">Run ID: <span className="break-all text-text-primary">{run.id}</span></p>
            {run.last_error && (
              <p className="md:col-span-3 text-warning">Letzter Fehler: {run.last_error}</p>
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
            <div className="mt-2 max-h-[360px] overflow-y-auto space-y-2 pr-1">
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
                        {isActive && <span className="rounded bg-warning/20 px-1.5 py-0.5 text-[10px] text-warning">Aktuell in Verarbeitung</span>}
                      </p>
                      <p className="text-[10px] text-text-muted">{mail.mail_state}</p>
                    </div>
                    <p className="mt-1 text-[11px] text-text-muted">
                      Absender: <span className="text-text-primary">{mail.sender || '—'}</span> | Stage:{' '}
                      <span className="text-text-primary">{mail.in_stage == null ? '—' : mail.in_stage ? 'ja' : 'nein'}</span>{' '}
                      ({mail.stage_match_reason || '—'}) | stage_item_id: <span className="text-text-primary">{mail.stage_item_id || '—'}</span>
                    </p>
                    <p className="mt-1 text-[11px] text-text-muted">
                      Check-Fortschritt: <span className="text-text-primary">{mail.checks_done || 0}/{mail.checks_total || 0}</span> ({mail.matching_percent || 0}%)
                    </p>
                    <details className="mt-1">
                      <summary className="cursor-pointer text-[11px] text-text-muted">Checks anzeigen</summary>
                      <div className="mt-2 space-y-1">
                        {(mail.checks || []).map((check) => (
                          <div key={`${mail.message_id}-${check.name}`} className="rounded border border-border-glow/20 bg-bg-base/20 p-1.5">
                            <p className="text-[11px]">
                              <span className="text-text-primary">{check.title}</span>{' '}
                              <span className="text-text-muted">({check.name})</span>{' '}
                              <span className={liveCheckStatusClass(check.status)}>{check.status}</span>
                            </p>
                            <div className="mt-1 h-1.5 w-full rounded bg-bg-base/60">
                              <div className="h-1.5 rounded bg-accent-soft transition-all duration-500" style={{ width: `${Number(check.percent || 0)}%` }} />
                            </div>
                            <p className="mt-1 text-[10px] text-text-muted">{check.detail || '—'}</p>
                          </div>
                        ))}
                      </div>
                    </details>
                  </div>
                )
              })}
            </div>
          </div>
        )}

        {recon && (
          <div className="mt-3 rounded border border-accent-soft/40 bg-accent-soft/10 p-3 text-xs">
            <p className="text-text-primary">No-loss Check</p>
            <p className="text-text-muted">
              Graph (mit Anhängen): {recon.graph_messages_with_attachments} | Stage Items: {recon.stage_total_items} | Fehlend: {recon.missing_messages_with_attachments} | Stage Attachments: {recon.stage_total_attachments}
            </p>
            <p className="text-text-muted">Scope: {(recon.scope_folder_paths || []).join(' | ') || '—'}</p>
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
            <p>Sonstiges: {kpis.sonstiges_count} | Auto-Match-Rate: {(kpis.auto_match_rate * 100).toFixed(1)}% | Review-Rate: {(kpis.review_rate * 100).toFixed(1)}%</p>
          </div>
        )}

        {tracking && (
          <div className="mt-3 rounded border border-border-glow/40 bg-bg-base/20 p-3 text-xs text-text-muted">
            <p>Tracking: Stage {tracking.total_stage} | Archiv {tracking.total_archived}</p>
            <p>OCR failed: {tracking.ocr_failed} | Fehlende Dateien: {tracking.missing_files}</p>
            <p className={tracking.stale_running_runs > 0 || (tracking.running_runs || 0) > 1 ? 'text-warning' : 'text-text-muted'}>
              Running Runs: {tracking.running_runs || 0} | Stale Runs: {tracking.stale_running_runs || 0}
            </p>
            {!!tracking.running_run_ids?.length && (
              <p className="break-all text-text-muted">Run IDs: {tracking.running_run_ids.join(', ')}</p>
            )}
            {!!tracking.matching_checks && (
              <div className="mt-2 rounded border border-border-glow/30 bg-bg-base/20 p-2">
                <p className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Matching-Checks (Treffer)</p>
                <div className="mt-1 grid gap-1 md:grid-cols-2">
                  {Object.entries(tracking.matching_checks || {}).map(([key, value]) => (
                    <p key={key} className="text-text-primary">{key}: {value}</p>
                  ))}
                </div>
              </div>
            )}
            {!!tracking.broken_attachment_ids_sample?.length && (
              <p className="break-all">Broken-Sample: {tracking.broken_attachment_ids_sample.join(', ')}</p>
            )}
          </div>
        )}

        {timesheetConcept && (
          <div className="mt-3 rounded border border-border-glow/40 bg-bg-base/20 p-3 text-xs text-text-muted">
            <p>Timesheet-Domain Konzept: <span className="text-text-primary">{timesheetConcept.domain_table_proposal}</span></p>
            <p>Statusfluss: <span className="text-text-primary">{(timesheetConcept.status_flow || []).join(' → ')}</span></p>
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
              className="h-28 w-full resize-y rounded border border-border bg-bg-elevated px-3 py-2 font-mono text-xs text-text-muted"
              value={notice}
              readOnly
            />
          </div>
        )}
      </section>

      <section className="askb-card w-full p-5">
        <p className="text-xs uppercase tracking-[0.24em] text-text-muted">Filter</p>
        <div className="mt-3 grid gap-3 md:grid-cols-4">
          <input className="askb-input" placeholder="Suche Betreff/Absender..." value={q} onChange={(e) => setQ(e.target.value)} />
          <select className="askb-input" value={classificationType} onChange={(e) => setClassificationType(e.target.value)}>
            <option value="">Klassifizierung: alle</option>
            {classificationOptions.map((opt) => (
              <option key={opt.value} value={opt.value}>{opt.label}</option>
            ))}
          </select>
          <select className="askb-input" value={entityKind} onChange={(e) => setEntityKind(e.target.value)}>
            <option value="">Entität: alle</option>
            {ENTITY_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>{opt.label}</option>
            ))}
          </select>
          <select className="askb-input" value={matchingStatus} onChange={(e) => setMatchingStatus(e.target.value)}>
            <option value="">Matching: alle</option>
            {MATCHING_STATUS_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>{opt.label}</option>
            ))}
          </select>
          <select className="askb-input" value={sourceFolderId} onChange={(e) => setSourceFolderId(e.target.value)}>
            <option value="">Ordner: alle</option>
            {folderOptions.map((opt) => (
              <option key={opt.id} value={opt.id}>{opt.label}</option>
            ))}
          </select>
          <input
            className="askb-input"
            placeholder="Run ID Filter (leer = alle)"
            value={runFilter}
            onChange={(e) => setRunFilter(e.target.value)}
          />
          <label className="mt-1 flex items-center gap-2 text-xs text-text-muted">
            <input type="checkbox" checked={includeProcessed} onChange={(e) => setIncludeProcessed(e.target.checked)} />
            Verarbeitete Einträge einblenden
          </label>
        </div>
      </section>

      <section className="askb-card w-full p-5">
        <p className="text-xs uppercase tracking-[0.24em] text-text-muted">
          Stage-1 Liste ({items.length})
        </p>
        <div className="mt-3 w-full overflow-x-auto">
          <table className="w-full table-fixed border-collapse text-xs">
            <colgroup>
              <col className="w-[4%]" />
              <col className="w-[8%]" />
              <col className="w-[14%]" />
              <col className="w-[12%]" />
              <col className="w-[14%]" />
              <col className="w-[7%]" />
              <col className="w-[10%]" />
              <col className="w-[8%]" />
              <col className="w-[10%]" />
              <col className="w-[8%]" />
              <col className="w-[9%]" />
              <col className="w-[6%]" />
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
                <th className="border-b border-border-glow px-2 py-2 text-left">Klassifizierung</th>
                <th className="border-b border-border-glow px-2 py-2 text-left">Entität</th>
                <th className="border-b border-border-glow px-2 py-2 text-left">Prematch</th>
                <th className="border-b border-border-glow px-2 py-2 text-left">Status</th>
                <th className="border-b border-border-glow px-2 py-2 text-left">Anhänge</th>
                <th className="border-b border-border-glow px-2 py-2 text-left">Bestätigen</th>
              </tr>
            </thead>
            <tbody>
              {items.map((row) => {
                const entityChoices = entityOptionsByKind[row.entity_kind] || []
                const classificationSelectOptions = (() => {
                  const byValue = new Map(classificationOptions.map((opt) => [String(opt.value), opt]))
                  const rowValue = String(row.classification_type || '').trim()
                  if (rowValue && !byValue.has(rowValue)) {
                    byValue.set(rowValue, {
                      value: rowValue,
                      label: row.classification_label_de || rowValue,
                    })
                  }
                  return [...byValue.values()]
                })()
                const expanded = expandedId === row.id
                const liveMail = liveMailByMessageId.get(String(row.message_id))
                const isActiveProcessing = Boolean(
                  run?.status === 'running' && runLiveLog?.currently_processing_message_id === row.message_id,
                )
                const isDone = row.processing_state === 'matched_confirmed' || row.processing_state === 'committed'
                const liveChecksDone = Number(liveMail?.checks_done || 0)
                const liveChecksTotal = Number(liveMail?.checks_total || 0)
                const ocrCheck = (liveMail?.checks || []).find((c) => c?.name === 'ocr_enrichment' || c?.name === 'ocr')
                const activeCheck = (liveMail?.checks || []).find((c) => c?.status === 'processing' || c?.status === 'pending')
                const ocrCheckPercent = Math.max(0, Math.min(100, Number(ocrCheck?.percent || 0)))
                const ocrReady = Boolean(row.ocr_ready)
                const checksPercent = liveChecksTotal > 0
                  ? Math.max(0, Math.min(100, Math.round((liveChecksDone / liveChecksTotal) * 100)))
                  : null
                const livePercent = checksPercent != null
                  ? checksPercent
                  : Math.max(0, Math.min(100, Number(liveMail?.matching_percent || 0)))
                const rawProcessPercent = isDone
                  ? 100
                  : liveMail
                    ? Math.max(isActiveProcessing ? 8 : 6, livePercent)
                    : isActiveProcessing
                      ? 8
                      : run?.status === 'running'
                        ? 4
                        : 0
                const processPercent = !ocrReady && rawProcessPercent >= 100 ? 99 : rawProcessPercent
                const processLabel = isDone
                  ? 'fertig'
                  : isActiveProcessing
                    ? 'läuft'
                    : liveMail?.mail_state
                      ? String(liveMail.mail_state)
                      : run?.status === 'running'
                        ? 'pending'
                        : 'offen'
                const processLabelWithGate = processLabel === 'ready_for_review' && !ocrReady
                  ? 'ready_for_review (OCR offen)'
                  : processLabel
                const processDetail = liveChecksTotal > 0
                  ? `${liveChecksDone}/${liveChecksTotal} Checks`
                  : liveMail?.stage_match_reason || row.processing_state || '—'
                const processStep = activeCheck?.title || activeCheck?.name || (isActiveProcessing ? 'verarbeite Mail' : 'warte')
                const isInvoiceRow = isInvoiceClassification(row.classification_type, row.classification_target_table)
                const fieldCount = isInvoiceRow
                  ? Number(row.invoice_fillable_count || 0)
                  : Number(row.document_fillable_count || 0)
                const fieldTotal = isInvoiceRow
                  ? Number(row.invoice_fillable_total || 0)
                  : Number(row.document_fillable_total || 0)
                const fieldLabel = isInvoiceRow ? 'Rechnungsfelder' : 'Scheinfelder'
                const persistedOcrDone = Number(row.ocr_done_count || 0)
                const persistedOcrFailed = Number(row.ocr_failed_count || 0)
                const persistedOcrTotal = Number(row.ocr_total_count || 0)
                const processBarClass = isDone
                  ? (ocrReady ? 'bg-success/80' : 'bg-warning/80')
                  : isActiveProcessing
                    ? 'bg-warning/80'
                    : 'bg-accent-soft/70'
                const processBarPendingAnim = !isDone && run?.status === 'running' && !isActiveProcessing && !liveMail
                  ? ' animate-pulse'
                  : ''
                const matchingPercent = Math.max(
                  0,
                  Math.min(
                    100,
                    row.matching_score != null
                      ? Math.round(Number(row.matching_score) * 100)
                      : Number(liveMail?.matching_percent || 0),
                  ),
                )
                const matchingBarClass = row.matching_status === 'matched'
                  ? 'bg-success/80'
                  : row.matching_status === 'needs_review'
                    ? 'bg-warning/80'
                    : 'bg-danger/70'
                return (
                  <Fragment key={row.id}>
                    <tr
                      key={row.id}
                      className="border-b border-border-glow/40 align-top cursor-pointer hover:bg-bg-base/20"
                      onClick={() => setExpandedId(expanded ? null : row.id)}
                    >
                      <td className="px-2 py-2" onClick={(e) => e.stopPropagation()}>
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
                        <p className="truncate text-text-primary">{row.sender_name || '—'}</p>
                        <p className="truncate text-text-muted">{row.sender_email || '—'}</p>
                        <div className="mt-1 rounded border border-border-glow/30 bg-bg-base/20 p-1.5">
                          <div className="mb-1 flex items-center justify-between text-[10px] text-text-muted">
                            <span>Prozess: {processLabelWithGate}</span>
                            <span>{processPercent ? `${processPercent}%` : '0%'}</span>
                          </div>
                          <div className="h-1.5 w-full rounded bg-bg-base/60">
                            <div
                              className={`h-1.5 rounded transition-all duration-500 ${processBarClass}${processBarPendingAnim}`}
                              style={{ width: `${processPercent}%` }}
                            />
                          </div>
                          <p className="mt-1 text-[10px] text-text-muted truncate">{processDetail}</p>
                          <div className="mt-1 flex items-center justify-between text-[10px] text-text-faint">
                            <span>Schritt: {processStep}</span>
                            <span>{fieldLabel}: {fieldCount}/{fieldTotal}</span>
                          </div>
                          <div className="mt-1.5 flex items-center justify-between text-[10px] text-text-muted">
                            <span>Dokumenten-Matching</span>
                            <span>{matchingPercent}%</span>
                          </div>
                          <div className="h-1.5 w-full rounded bg-bg-base/60">
                            <div
                              className={`h-1.5 rounded transition-all duration-500 ${matchingBarClass}`}
                              style={{ width: `${matchingPercent}%` }}
                            />
                          </div>
                          <div className="mt-1 flex items-center justify-between text-[10px] text-text-faint">
                            <span>OCR</span>
                            <span>
                              {persistedOcrTotal > 0
                                ? `${persistedOcrDone}/${persistedOcrTotal} (fail ${persistedOcrFailed})`
                                : (ocrReady ? 'fertig' : `${ocrCheckPercent}%`)}
                            </span>
                          </div>
                        </div>
                      </td>
                      <td className="px-2 py-2 text-text-primary">{clip(row.subject, 88)}</td>
                      <td className="px-2 py-2 text-text-muted">{clip(row.body_preview, 96)}</td>
                      <td className="px-2 py-2 text-text-muted">{clip(row.source_folder_name || row.source_folder_id || '—', 18)}</td>
                      <td className="px-2 py-2" onClick={(e) => e.stopPropagation()}>
                        <select
                          className={TABLE_SELECT_CLASS}
                          value={row.classification_type}
                          onChange={(e) =>
                            patchMutation.mutate({
                              id: row.id,
                              payload: { classification_type: e.target.value },
                            })
                          }
                        >
                          {classificationSelectOptions.map((opt) => (
                            <option key={opt.value} value={opt.value}>{opt.label}</option>
                          ))}
                        </select>
                        <div className="mt-1 flex items-center gap-1">
                          <span className={storageConceptBadgeClass(row.storage_concept_status)}>
                            {row.storage_concept_status || 'n/a'}
                          </span>
                          <span className="text-[10px] text-text-muted">{row.storage_concept_label || '—'}</span>
                        </div>
                      </td>
                      <td className="px-2 py-2" onClick={(e) => e.stopPropagation()}>
                        <select
                          className={TABLE_SELECT_CLASS}
                          value={row.entity_kind}
                          onChange={(e) =>
                            patchMutation.mutate({
                              id: row.id,
                              payload: { entity_kind: e.target.value },
                            })
                          }
                        >
                          {ENTITY_OPTIONS.map((opt) => (
                            <option key={opt.value} value={opt.value}>{opt.label}</option>
                          ))}
                        </select>
                      </td>
                      <td className="px-2 py-2" onClick={(e) => e.stopPropagation()}>
                        <select
                          className={TABLE_SELECT_CLASS}
                          value={row.prematch_entity_id || ''}
                          onChange={(e) => {
                            const option = entityChoices.find((x) => String(x.id) === String(e.target.value))
                            patchMutation.mutate({
                              id: row.id,
                              payload: {
                                prematch_entity_id: e.target.value || null,
                                prematch_label: option?.label || null,
                              },
                            })
                          }}
                        >
                          <option value="">- kein Prematch -</option>
                          {entityChoices.map((opt) => (
                            <option key={opt.id} value={opt.id}>{opt.label}</option>
                          ))}
                        </select>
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
                          <span className={qualityBadgeClass(row.matching_quality)}>{row.matching_quality || 'n/a'}</span>
                          <span className="text-[10px] text-text-muted">{row.matching_score != null ? `${Math.round(row.matching_score * 100)}%` : '—'}</span>
                        </div>
                        <p className="mt-1 text-[10px] text-text-muted">{row.processing_state}</p>
                      </td>
                      <td className="px-2 py-2" onClick={(e) => e.stopPropagation()}>
                        <span className="text-text-primary">{row.attachment_count} Anhänge</span>
                      </td>
                      <td className="px-2 py-2" onClick={(e) => e.stopPropagation()}>
                        <button
                          type="button"
                          className="rounded border border-success/60 px-2 py-1 text-[10px] uppercase tracking-[0.16em] text-success hover:bg-success/10"
                          onClick={() =>
                            confirmMutation.mutate({
                              id: row.id,
                              payload: confirmPayload,
                            })
                          }
                          disabled={confirmMutation.isPending}
                        >
                          Bestätigen
                        </button>
                        {!!confirmErrorById[row.id] && (
                          <p className="mt-1 max-w-[220px] text-[10px] text-warning">{confirmErrorById[row.id]}</p>
                        )}
                      </td>
                    </tr>
                    {expanded && (
                      <tr className="border-b border-border-glow/20 bg-bg-base/20">
                        <td colSpan={12} className="px-3 py-3 text-xs">
                          <div className="grid gap-2 md:grid-cols-2">
                            <p className="text-text-muted">Message ID: <span className="break-all text-text-primary">{row.message_id}</span></p>
                            <p className="text-text-muted">Internet Message ID: <span className="break-all text-text-primary">{row.internet_message_id || '—'}</span></p>
                            <p className="text-text-muted">Run ID: <span className="break-all text-text-primary">{row.run_id || '—'}</span></p>
                            <p className="text-text-muted">Ordnerpfad: <span className="break-all text-text-primary">{row.source_folder_path || '—'}</span></p>
                            <p className="text-text-muted">Prematch Reason: <span className="text-text-primary">{row.prematch_reason || '—'}</span></p>
                            <p className="text-text-muted">Prematch Confidence: <span className="text-text-primary">{row.prematch_confidence ?? '—'}</span></p>
                            <p className="text-text-muted">Matching Reasons: <span className="text-text-primary break-all">{JSON.stringify(row.matching_reasons || {})}</span></p>
                            <p className="text-text-muted">Committed at: <span className="text-text-primary">{row.committed_at || '—'}</span></p>
                          </div>
                          {!!row.stage_timeline?.length && (
                            <div className="mt-2 rounded border border-border-glow/40 bg-bg-base/20 p-2">
                              <p className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Pipeline Status</p>
                              <div className="mt-1 grid gap-1 md:grid-cols-2">
                                {row.stage_timeline.map((step) => (
                                  <p key={`${row.id}-${step.stage}`} className="text-text-primary">
                                    {step.stage}: {step.status} ({step.detail})
                                  </p>
                                ))}
                              </div>
                            </div>
                          )}
                          {row.signature_text && (
                            <div className="mt-2 rounded border border-border-glow/40 p-2 text-text-muted">
                              Signatur: {row.signature_text}
                            </div>
                          )}
                          {researchQuery.data && expandedId === row.id && (
                            <div className="mt-3 grid gap-2 rounded border border-accent-soft/40 bg-bg-base/20 p-2 md:grid-cols-2">
                              <div>
                                <p className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Querresearch beste Treffer</p>
                                <p className="mt-1 text-text-primary">Subunternehmer: {(researchQuery.data.best.subunternehmer || []).map((h) => h.label).join(' | ') || '—'}</p>
                                <p className="text-text-primary">Kunden: {(researchQuery.data.best.kunde || []).map((h) => h.label).join(' | ') || '—'}</p>
                                <p className="text-text-primary">Kontakte: {(researchQuery.data.best.kundenkontakt || []).map((h) => h.label).join(' | ') || '—'}</p>
                                <p className="text-text-primary">Lieferanten: {(researchQuery.data.best.lieferant || []).map((h) => h.label).join(' | ') || '—'}</p>
                              </div>
                              <div>
                                <p className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Datei-Hash Bestand</p>
                                {(researchQuery.data.best.documents_by_hash || []).map((docHit) => (
                                  <p key={docHit.attachment_id} className="text-text-primary">
                                    {docHit.attachment_name}: {docHit.existing_document_id} ({docHit.reason})
                                  </p>
                                ))}
                                {!researchQuery.data.best.documents_by_hash?.length && (
                                  <p className="text-text-muted">Keine vorhandenen Dokumente per Hash gefunden.</p>
                                )}
                                {!!researchQuery.data.alternatives?.documents_by_hash?.length && (
                                  <div className="mt-1">
                                    <p className="text-[10px] text-text-muted">
                                      Ohne Treffer ({researchQuery.data.alternatives.documents_by_hash.length})
                                    </p>
                                    {researchQuery.data.alternatives.documents_by_hash.slice(0, 5).map((docHit) => (
                                      <p key={`alt-${docHit.attachment_id}`} className="text-text-muted">
                                        {docHit.attachment_name}: {docHit.reason}
                                      </p>
                                    ))}
                                  </div>
                                )}
                              </div>
                            </div>
                          )}
                          {expandedId === row.id && (
                            <div className="mt-3">
                              <p className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Übernahmeaktionen</p>
                              <div className="mt-2 flex flex-wrap gap-2">
                                {actionButtonsForClassification(row.classification_type).map((action) => (
                                  <button
                                    key={action}
                                    type="button"
                                    className="rounded border border-border-glow/60 px-2 py-1 text-[10px] uppercase tracking-[0.16em] text-text-primary hover:bg-bg-base/40"
                                    onClick={() => {
                                      if (action.startsWith('create_')) {
                                        openCreateForm(row, action, researchQuery.data?.takeover_suggestion || {})
                                        return
                                      }
                                      applyActionMutation.mutate({
                                        id: row.id,
                                        action_type: action,
                                        payload: {
                                          entity_id: row.prematch_entity_id,
                                          entity_kind: row.entity_kind,
                                          label: row.prematch_label,
                                          contractor_name: row.sender_name || 'Unbekannt',
                                          company_name: row.sender_name || 'Neue Firma',
                                          name: row.sender_name || 'Neuer Lieferant',
                                          email: row.sender_email,
                                          last_name: row.sender_name || 'Kontakt',
                                          customer_id: row.prematch_entity_id,
                                        },
                                      })
                                    }}
                                    disabled={applyActionMutation.isPending}
                                  >
                                    {action}
                                  </button>
                                ))}
                              </div>
                            </div>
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
                                          onClick={() =>
                                            confirmMutation.mutate({
                                              id: row.id,
                                              payload: confirmPayload,
                                            })
                                          }
                                          disabled={confirmMutation.isPending}
                                        >
                                          Alle Anhänge klassifizieren + bestätigen
                                        </button>
                                        {!!confirmErrorById[row.id] && (
                                          <p className="mt-1 text-[10px] text-warning">{confirmErrorById[row.id]}</p>
                                        )}
                                      </div>
                                    )}
                                  </div>
                                )}
                                {(attachmentsQuery.isPending || attachmentsQuery.isLoading) && (
                                  <p className="text-text-muted">Anhänge werden geladen…</p>
                                )}
                                {attachmentsQuery.isError && (
                                  <p className="text-warning">
                                    Anhänge konnten nicht geladen werden: {attachmentsQuery.error?.response?.data?.detail || attachmentsQuery.error?.message || 'unbekannt'}
                                  </p>
                                )}
                                {(attachmentsQuery.data || []).map((a) => (
                                  <div key={a.id} className="rounded border border-border-glow/40 bg-bg-base/30 px-3 py-2">
                                    <p className="text-text-primary">{a.attachment_name}</p>
                                    <p className="text-text-muted">{a.mime_type || '—'} | {a.size_bytes || 0} bytes</p>
                                    <p className="text-text-muted break-all">hash: {a.file_hash}</p>
                                    <p className="text-text-muted break-all">doc: {a.existing_document_id || '—'}</p>
                                    <p className="text-text-muted">OCR: {a.ocr_status} | Text leer: {a.text_is_empty ? 'ja' : 'nein'}</p>
                                    {a.analysis_status && (
                                      <p className="text-text-muted">Analyse: {a.analysis_status}</p>
                                    )}
                                    {a.analysis_error && (
                                      <p className="text-warning break-all">Analysefehler: {a.analysis_error}</p>
                                    )}
                                    <p className="text-text-muted">
                                      Rechnungsfelder befüllbar: {a.invoice_fillable_count || 0}/{a.invoice_fillable_total || 0}
                                    </p>
                                    {!!a.invoice_fillable_fields?.length && (
                                      <p className="text-text-muted break-words">
                                        Felder: {a.invoice_fillable_fields.join(', ')}
                                      </p>
                                    )}
                                    {a.is_broken && (
                                      <p className="text-danger">Anhang ist als broken markiert (Datei fehlt/defekt).</p>
                                    )}
                                    {a.existing_document_file_available && (
                                      <p className="text-success">Duplikat-Datei ist ueber vorhandenes Dokument aufloesbar.</p>
                                    )}
                                    <p className="text-text-muted break-all">Klassifizierung-Hinweis: {a.extracted_classification || '—'}</p>
                                    {a.translation_text_de && (
                                      <p className="text-text-muted break-all">Übersetzung (DE): {clip(a.translation_text_de, 220)}</p>
                                    )}
                                    {isSpreadsheetAttachment(a) && (
                                      <p className="text-warning">
                                        XLS/XLSX: sichere Download-Strategie aktiv (Inline-Vorschau optionaler Folgeschritt).
                                      </p>
                                    )}
                                    <div className="mt-1 flex items-center gap-2">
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
                                        {(a.is_duplicate && a.existing_document_id && Number(a.invoice_fillable_count || 0) >= 8)
                                          ? 'OCR optional (Duplikat)'
                                          : analyzeAttachmentMutation.isPending && activeAnalyzeAttachmentId === String(a.id)
                                          ? 'OCR läuft …'
                                          : 'OCR/Analyse'}
                                      </button>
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
                                ))}
                                {attachmentsQuery.isSuccess && !attachmentsQuery.data?.length && (
                                  <p className="text-text-muted">Keine Anhänge gefunden.</p>
                                )}
                                {selectedAttachment && (currentAttachment?.mail_stage_item_id === row.id || selectedAttachment.mail_stage_item_id === row.id) && (
                                  <div className="mt-3 rounded border border-accent-soft/40 bg-bg-base/10 p-3">
                                    <p className="text-[10px] uppercase tracking-[0.16em] text-text-muted">
                                      {isInvoiceClassification(row.classification_type, row.classification_target_table)
                                        ? 'Inline-Rechnungsklassifizierung'
                                        : 'Inline-Dokumentklassifizierung'}
                                    </p>
                                    <div className="mt-2 grid gap-3 lg:grid-cols-2">
                                      <div className="rounded border border-border-glow/40 bg-bg-base/20 p-2">
                                        <p className="mb-2 text-xs text-text-muted">
                                          Dokument: {currentAttachment?.attachment_name || selectedAttachment.attachment_name}
                                        </p>
                                        {(blobQuery.isPending || blobQuery.isLoading) && <p className="text-xs text-text-muted">Lade Dokument…</p>}
                                        {blobQuery.isError && <p className="text-xs text-warning">{attachmentBlobErrorText(blobQuery.error)}</p>}
                                        {blobQuery.data && attachmentKind(currentAttachment || selectedAttachment) === 'image' && (
                                          <img src={blobQuery.data} alt={(currentAttachment || selectedAttachment).attachment_name} className="max-h-[70vh] w-auto" />
                                        )}
                                        {blobQuery.data && attachmentKind(currentAttachment || selectedAttachment) === 'pdf' && (
                                          <iframe title="attachment-inline-viewer" src={blobQuery.data} className="h-[70vh] w-full" />
                                        )}
                                        {blobQuery.data && attachmentKind(currentAttachment || selectedAttachment) === 'other' && (
                                          <a className="text-sm text-accent-soft underline" href={blobQuery.data} target="_blank" rel="noreferrer">
                                            Download / In neuem Tab öffnen
                                          </a>
                                        )}
                                      </div>
                                      <div className="rounded border border-border-glow/40 bg-bg-base/20 p-2">
                                        {isInvoiceClassification(row.classification_type, row.classification_target_table) ? (
                                          <>
                                            <p className="mb-2 text-xs text-text-muted">
                                              Rechnungsfelder: {currentAttachment?.invoice_fillable_count || 0}/{currentAttachment?.invoice_fillable_total || 0} befüllbar
                                            </p>
                                            {invoiceForm?.attachmentId === (currentAttachment?.id || selectedAttachment.id) ? (
                                              <>
                                                <div className="grid gap-2 md:grid-cols-2">
                                                  {Object.entries(invoiceForm.values).map(([key, value]) => {
                                                    const meta = currentAttachment?.invoice_field_meta?.[key] || {}
                                                    const state = meta.validation_state || (String(value || '').trim() ? 'filled' : 'empty')
                                                    const isBooleanField = key === 'tax_exchange'
                                                    return (
                                                      <label key={key} className="flex flex-col gap-1">
                                                        <div className="flex items-center justify-between gap-2">
                                                          <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">{key}</span>
                                                          <span className={invoiceFieldStatusClass(state)}>
                                                            {state} / {meta.source || 'manual'} / {meta.confidence ?? 0}
                                                          </span>
                                                        </div>
                                                        {isBooleanField ? (
                                                          <select
                                                            className="askb-input"
                                                            value={value === true ? 'true' : value === false ? 'false' : ''}
                                                            onChange={(e) =>
                                                              setInvoiceForm((prev) => ({
                                                                ...prev,
                                                                values: {
                                                                  ...prev.values,
                                                                  [key]:
                                                                    e.target.value === 'true'
                                                                      ? true
                                                                      : e.target.value === 'false'
                                                                        ? false
                                                                        : '',
                                                                },
                                                              }))
                                                            }
                                                          >
                                                            <option value="">—</option>
                                                            <option value="true">true</option>
                                                            <option value="false">false</option>
                                                          </select>
                                                        ) : (
                                                          <input
                                                            className="askb-input"
                                                            value={value || ''}
                                                            onChange={(e) =>
                                                              setInvoiceForm((prev) => ({
                                                                ...prev,
                                                                values: { ...prev.values, [key]: e.target.value },
                                                              }))
                                                            }
                                                          />
                                                        )}
                                                      </label>
                                                    )
                                                  })}
                                                </div>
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
                                                    onClick={() => setInvoiceForm(null)}
                                                  >
                                                    Editor schließen
                                                  </button>
                                                </div>
                                              </>
                                            ) : (
                                              <button
                                                type="button"
                                                className="rounded border border-success/60 px-3 py-2 text-xs uppercase tracking-[0.16em] text-success"
                                                onClick={() =>
                                                  startInvoiceForm(row, currentAttachment || selectedAttachment, {
                                                    ...(researchQuery.data?.takeover_suggestion || {}),
                                                    ...((currentAttachment || selectedAttachment).invoice_prefill || {}),
                                                  })
                                                }
                                              >
                                                Rechnungsklassifizierung öffnen
                                              </button>
                                            )}
                                          </>
                                        ) : (
                                          <>
                                            <p className="mb-2 text-xs text-text-muted">
                                              Dokument-Klassifizierung (Documents-Logik) für {row.classification_type || 'nicht gesetzt'}
                                            </p>
                                            <div className="grid gap-2 md:grid-cols-2">
                                              <label className="flex flex-col gap-1">
                                                <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Dokumenttyp</span>
                                                <select
                                                  className={TABLE_SELECT_CLASS}
                                                  value={row.classification_type}
                                                  onChange={(e) =>
                                                    patchMutation.mutate({
                                                      id: row.id,
                                                      payload: { classification_type: e.target.value },
                                                    })
                                                  }
                                                >
                                                  {classificationSelectOptions.map((opt) => (
                                                    <option key={opt.value} value={opt.value}>{opt.label}</option>
                                                  ))}
                                                </select>
                                              </label>
                                              <label className="flex flex-col gap-1">
                                                <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Entity-Typ</span>
                                                <select
                                                  className={TABLE_SELECT_CLASS}
                                                  value={row.entity_kind}
                                                  onChange={(e) =>
                                                    patchMutation.mutate({
                                                      id: row.id,
                                                      payload: { entity_kind: e.target.value, prematch_entity_id: null, prematch_label: null },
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
                                                  value={row.prematch_entity_id || ''}
                                                  onChange={(e) => {
                                                    const option = entityChoices.find((x) => String(x.id) === String(e.target.value))
                                                    patchMutation.mutate({
                                                      id: row.id,
                                                      payload: {
                                                        prematch_entity_id: e.target.value || null,
                                                        prematch_label: option?.label || null,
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
                                                  <div className="mt-2 grid gap-2 md:grid-cols-2">
                                                    {Object.entries(documentForm.values).map(([key, value]) => (
                                                      <label key={key} className="flex flex-col gap-1">
                                                        <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">{key}</span>
                                                        <input
                                                          className="askb-input"
                                                          value={value || ''}
                                                          onChange={(e) =>
                                                            setDocumentForm((prev) => ({
                                                              ...prev,
                                                              values: { ...prev.values, [key]: e.target.value },
                                                            }))
                                                          }
                                                        />
                                                      </label>
                                                    ))}
                                                  </div>
                                                  <div className="mt-3 flex flex-wrap gap-2">
                                                    <button
                                                      type="button"
                                                      className="askb-button-primary px-4 py-2 text-xs uppercase tracking-[0.16em]"
                                                      onClick={submitDocumentForm}
                                                      disabled={applyActionMutation.isPending}
                                                    >
                                                      Dokumentdaten speichern
                                                    </button>
                                                    <button
                                                      type="button"
                                                      className="rounded border border-border-glow/60 px-4 py-2 text-xs uppercase tracking-[0.16em] text-text-muted"
                                                      onClick={() => setDocumentForm(null)}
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
                            </div>
                          )}
                        </td>
                      </tr>
                    )}
                  </Fragment>
                )
              })}
              {!items.length && (
                <tr>
                  <td colSpan={12} className="px-2 py-3 text-sm text-text-muted">
                    Keine Stage-1 Einträge.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </section>

      <section className="askb-card w-full p-5">
        <p className="text-xs uppercase tracking-[0.24em] text-text-muted">
          E-Mail-Liste / Archiv ({archiveQuery.data?.total || 0})
        </p>
        <div className="mt-3 max-h-72 overflow-auto rounded border border-border-glow/40">
          <table className="w-full border-collapse text-xs">
            <thead className="bg-bg-base/30 text-text-muted uppercase tracking-[0.16em]">
              <tr>
                <th className="px-2 py-2 text-left">Datum</th>
                <th className="px-2 py-2 text-left">Absender</th>
                <th className="px-2 py-2 text-left">Betreff</th>
                <th className="px-2 py-2 text-left">Klassifizierung</th>
                <th className="px-2 py-2 text-left">Status</th>
              </tr>
            </thead>
            <tbody>
              {archiveItems.map((row) => (
                <tr key={row.id} className="border-t border-border-glow/20">
                  <td className="px-2 py-2 text-text-muted">{formatDate(row.committed_at || row.created_at)}</td>
                  <td className="px-2 py-2 text-text-primary">{clip(row.message_sender_name || row.message_sender_email || '—', 40)}</td>
                  <td className="px-2 py-2 text-text-muted">{clip(row.message_subject, 60)}</td>
                  <td className="px-2 py-2 text-text-primary">{row.classification_type || '—'}</td>
                  <td className="px-2 py-2 text-text-muted">{row.processing_state}</td>
                </tr>
              ))}
              {!archiveItems.length && (
                <tr>
                  <td colSpan={5} className="px-2 py-3 text-sm text-text-muted">
                    Keine archivierten E-Mails.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </section>

      {createEntityForm && (
        <div className="fixed inset-0 z-40 flex items-center justify-center bg-black/70 p-4" onClick={() => setCreateEntityForm(null)}>
          <section className="askb-card w-full max-w-3xl p-5" onClick={(event) => event.stopPropagation()}>
            <p className="text-xs uppercase tracking-[0.24em] text-text-muted">
              Übernahmeformular: {createEntityForm.action}
            </p>
            <div className="mt-3 grid gap-3 md:grid-cols-2">
              {Object.entries(createEntityForm.values).map(([key, value]) => (
                <label key={key} className="flex flex-col gap-1">
                  <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">{key}</span>
                  <input
                    className="askb-input"
                    value={value || ''}
                    onChange={(e) =>
                      setCreateEntityForm((prev) => ({
                        ...prev,
                        values: { ...prev.values, [key]: e.target.value },
                      }))
                    }
                  />
                </label>
              ))}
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

    </div>
  )
}
