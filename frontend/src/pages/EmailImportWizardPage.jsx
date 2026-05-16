import { Fragment, useEffect, useMemo, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, contractorsApi, customersApi, documentsApi, emailStageApi } from '../lib/api'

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
const BATCH_MAX = 100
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
    return ['link_entity', 'create_kunde', 'create_mandant']
  }
  if (classification === 'contract') {
    return ['link_entity', 'create_kunde', 'create_mandant', 'create_lieferant']
  }
  return ['link_entity', 'create_subunternehmer', 'create_kunde', 'create_mandant', 'create_lieferant']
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

export function EmailImportWizardPage() {
  const qc = useQueryClient()
  const [q, setQ] = useState('')
  const [classificationType, setClassificationType] = useState('')
  const [entityKind, setEntityKind] = useState('')
  const [matchingStatus, setMatchingStatus] = useState('')
  const [sourceFolderId, setSourceFolderId] = useState('')
  const [runFilter, setRunFilter] = useState('')
  const [includeProcessed, setIncludeProcessed] = useState(false)
  const [notice, setNotice] = useState('')
  const [commitResult, setCommitResult] = useState(null)
  const [expandedId, setExpandedId] = useState(null)
  const [selectedIds, setSelectedIds] = useState(() => new Set())
  const [confirmOnlyReady, setConfirmOnlyReady] = useState(true)
  const [confirmMinScore, setConfirmMinScore] = useState('0.85')
  const [allowManualWithoutOcr, setAllowManualWithoutOcr] = useState(false)
  const [selectedAttachment, setSelectedAttachment] = useState(null)
  const [createEntityForm, setCreateEntityForm] = useState(null)
  const [invoiceForm, setInvoiceForm] = useState(null)
  const [runId, setRunId] = useState(null)
  const autoAnalyzedIdsRef = useRef(new Set())

  const contractorsQuery = useQuery({
    queryKey: ['contractors-for-email-prematch'],
    queryFn: contractorsApi.list,
  })
  const customersQuery = useQuery({
    queryKey: ['customers-for-email-prematch'],
    queryFn: () => customersApi.list({}),
  })
  const suppliersQuery = useQuery({
    queryKey: ['suppliers-for-email-prematch'],
    queryFn: () => api.get('/suppliers').then((r) => r.data),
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
    mutationFn: () => emailStageApi.startRun({ mode: 'full', top: 100 }),
    onSuccess: (data) => {
      setRunId(data.id)
      setRunFilter(String(data.id))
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
            setRunFilter(String(active.id))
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
  const runProgressQuery = useQuery({
    queryKey: ['email-stage-run-progress', runId],
    queryFn: () => emailStageApi.getRunProgress(runId),
    enabled: Boolean(runId),
    refetchInterval: runQuery.data?.status === 'running' ? 2500 : false,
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
    mutationFn: () => emailStageApi.resumeRun(runId, { top: 100 }),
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
      setNotice(`Run abgebrochen: ${data.id}`)
    },
    onError: (err) => setNotice(`Cancel Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`),
  })
  const cancelRunningRunsMutation = useMutation({
    mutationFn: (payload) => emailStageApi.cancelRunningRuns(payload),
    onSuccess: (data) => {
      setNotice(`Run-Cleanup: ${data.cancelled}/${data.running_before} laufende Runs beendet`)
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
    queryKey: ['email-stage-items', q, classificationType, entityKind, matchingStatus, sourceFolderId, runFilter, includeProcessed],
    queryFn: () =>
      emailStageApi.listItems({
        q: q || undefined,
        classification_type: classificationType || undefined,
        entity_kind: entityKind || undefined,
        matching_status: matchingStatus || undefined,
        source_folder_id: sourceFolderId || undefined,
        run_id: runFilter || undefined,
        include_processed: includeProcessed || undefined,
        limit: 300,
        offset: 0,
      }),
    refetchInterval: runQuery.data?.status === 'running' ? 4000 : false,
  })

  const attachmentsQuery = useQuery({
    queryKey: ['email-stage-attachments', expandedId],
    queryFn: () => emailStageApi.listAttachments(expandedId),
    enabled: Boolean(expandedId),
    onSuccess: (rows) => {
      if (!expandedId || !rows?.length) return
      setSelectedAttachment((prev) => (prev?.id === rows[0].id ? prev : rows[0]))
    },
  })

  const archiveQuery = useQuery({
    queryKey: ['email-stage-archive', q, classificationType, entityKind],
    queryFn: () =>
      emailStageApi.listArchive({
        q: q || undefined,
        classification_type: classificationType || undefined,
        entity_kind: entityKind || undefined,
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
    },
    onError: (err) => setNotice(`Übernahme Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`),
  })

  const confirmMutation = useMutation({
    mutationFn: ({ id, payload }) => emailStageApi.confirmItem(id, payload),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['email-stage-items'] })
      qc.invalidateQueries({ queryKey: ['email-stage-archive'] })
      qc.invalidateQueries({ queryKey: ['email-stage-action-events', expandedId] })
      setNotice('Eintrag bestätigt.')
    },
    onError: (err) => setNotice(`Bestätigung Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`),
  })

  const batchConfirmMutation = useMutation({
    mutationFn: (payload) => emailStageApi.confirmBatch(payload),
    onSuccess: (data) => {
      setNotice(
        `Batch-Bestätigung: ${data.total_processed}/${data.total_requested} bestätigt, ${data.total_failed} Fehler, ${data.total_skipped} übersprungen`,
      )
      qc.invalidateQueries({ queryKey: ['email-stage-items'] })
      qc.invalidateQueries({ queryKey: ['email-stage-archive'] })
      qc.invalidateQueries({ queryKey: ['email-stage-kpis'] })
      setSelectedIds(new Set())
    },
    onError: (err) => setNotice(`Batch-Bestätigung Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`),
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
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['email-stage-items'] })
      qc.invalidateQueries({ queryKey: ['email-stage-attachments', expandedId] })
      qc.invalidateQueries({ queryKey: ['email-stage-research', expandedId] })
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
      setNotice(`Batch-Commit: ${data.total_processed}/${data.total_requested} verarbeitet, ${data.total_failed} Fehler`)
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
    },
    onError: (err) => setNotice(`Rechnungsformular Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`),
  })

  const blobQuery = useQuery({
    queryKey: ['mail-stage-attachment-blob', selectedAttachment?.id],
    enabled: Boolean(selectedAttachment?.id),
    queryFn: async () => {
      const response = await api.get(`/mail-stage/attachments/${selectedAttachment.id}/file`, {
        responseType: 'blob',
      })
      return URL.createObjectURL(response.data)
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

  const items = listQuery.data?.items || []
  const documentTypes = documentTypesQuery.data || []
  const classificationOptions = useMemo(
    () => documentTypes.map((docType) => ({ value: docType.code, label: docType.label_de || docType.code })),
    [documentTypes],
  )
  const contractors = contractorsQuery.data || []
  const customers = customersQuery.data || []
  const suppliers = suppliersQuery.data || []
  const entityOptionsByKind = useMemo(() => {
    return {
      subunternehmer: contractors.map((c) => ({ id: c.id, label: `${c.contractor_name} ${c.contractor_first_name || ''}`.trim() })),
      kunde: customers.map((c) => ({ id: c.id, label: c.company_name })),
      mandant: customers.map((c) => ({ id: c.id, label: c.company_name })),
      lieferant: suppliers.map((s) => ({ id: s.id, label: s.name })),
      unknown: [],
    }
  }, [contractors, customers, suppliers])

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
    const rows = attachmentsQuery.data || []
    if (!rows.length) return

    // Auto-trigger OCR/analyze for empty or pending attachments.
    for (const att of rows) {
      const shouldAnalyze = att.ocr_status !== 'done' || att.text_is_empty
      if (!shouldAnalyze || autoAnalyzedIdsRef.current.has(att.id)) continue
      autoAnalyzedIdsRef.current.add(att.id)
      analyzeAttachmentMutation.mutate({ attachmentId: att.id, force: false })
    }
  }, [expandedId, attachmentsQuery.data, analyzeAttachmentMutation])

  useEffect(() => {
    if (!selectedAttachment?.id) return
    analyzeAttachmentMutation.mutate({ attachmentId: selectedAttachment.id, force: false })
  }, [selectedAttachment?.id])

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
      },
    })
  }

  function submitCreateEntityForm() {
    if (!createEntityForm) return
    const row = items.find((it) => it.id === createEntityForm.rowId)
    if (!row) return
    const v = createEntityForm.values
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
    setCreateEntityForm(null)
  }

  function startInvoiceForm(attachment, suggestion = {}) {
    setInvoiceForm({
      attachmentId: attachment.id,
      values: {
        sender_type: entityKind || 'lieferant',
        invoice_type: 'incoming',
        paid_status: 'open',
        invoice_nr: suggestion.invoice_nr || '',
        value_euro: suggestion.value_euro || '',
        sender_name: suggestion.sender_name || '',
        sender_firstname: suggestion.sender_firstname || '',
        sender_company: suggestion.sender_company || '',
        sender_street: suggestion.sender_street || '',
        sender_hausnr: suggestion.sender_hausnr || '',
        sender_plz: suggestion.sender_plz || '',
        sender_city: suggestion.sender_city || '',
        sender_country: suggestion.sender_country || 'Deutschland',
        sender_email: suggestion.sender_email || '',
        recipient_name: '',
        recipient_firstname: '',
        recipient_company: '',
        recipient_street: '',
        recipient_hausnr: '',
        recipient_city: '',
        recipient_plz: '',
        recipient_country: 'Deutschland',
      },
    })
  }

  function submitInvoiceForm() {
    if (!invoiceForm) return
    upsertAttachmentInvoiceMutation.mutate({
      attachmentId: invoiceForm.attachmentId,
      payload: invoiceForm.values,
    })
    setInvoiceForm(null)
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

        {notice && <p className="mt-3 text-xs text-text-muted">{notice}</p>}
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
            placeholder="Run ID Filter"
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
          Stage-1 Liste ({listQuery.data?.total || 0})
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
                const classificationSelectOptions = classificationOptions.some((opt) => opt.value === row.classification_type)
                  ? classificationOptions
                  : [{ value: row.classification_type, label: row.classification_label_de || row.classification_type }, ...classificationOptions]
                const expanded = expandedId === row.id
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
                                    {docHit.attachment_name}: {docHit.existing_document_id}
                                  </p>
                                ))}
                                {!researchQuery.data.best.documents_by_hash?.length && (
                                  <p className="text-text-muted">Keine vorhandenen Dokumente per Hash gefunden.</p>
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
                                    {a.is_broken && (
                                      <p className="text-danger">Anhang ist als broken markiert (Datei fehlt/defekt).</p>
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
                                        onClick={() => startInvoiceForm(a, researchQuery.data?.takeover_suggestion || {})}
                                      >
                                        Klassifizierung
                                      </button>
                                      <button
                                        type="button"
                                        className="rounded border border-warning/60 px-2 py-1 text-[10px] uppercase tracking-[0.16em] text-warning"
                                        onClick={() => analyzeAttachmentMutation.mutate({ attachmentId: a.id, force: true })}
                                        disabled={analyzeAttachmentMutation.isPending}
                                      >
                                        OCR/Analyse
                                      </button>
                                      <a
                                        className="text-[10px] uppercase tracking-[0.16em] text-accent-soft underline"
                                        href={emailStageApi.attachmentFileUrl(a.id)}
                                        target="_blank"
                                        rel="noreferrer"
                                      >
                                        Download
                                      </a>
                                    </div>
                                  </div>
                                ))}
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

      {invoiceForm && (
        <div className="fixed inset-0 z-40 flex items-center justify-center bg-black/70 p-4" onClick={() => setInvoiceForm(null)}>
          <section className="askb-card w-full max-w-4xl p-5" onClick={(event) => event.stopPropagation()}>
            <p className="text-xs uppercase tracking-[0.24em] text-text-muted">
              Rechnungs-Klassifizierung (Attachment)
            </p>
            <div className="mt-3 grid gap-3 md:grid-cols-2">
              {Object.entries(invoiceForm.values).map(([key, value]) => (
                <label key={key} className="flex flex-col gap-1">
                  <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">{key}</span>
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
                </label>
              ))}
            </div>
            <div className="mt-4 flex gap-2">
              <button type="button" className="askb-button-primary px-4 py-2 text-xs uppercase tracking-[0.16em]" onClick={submitInvoiceForm}>
                Rechnungsdaten übernehmen
              </button>
              <button type="button" className="rounded border border-border-glow/60 px-4 py-2 text-xs uppercase tracking-[0.16em] text-text-muted" onClick={() => setInvoiceForm(null)}>
                Abbrechen
              </button>
            </div>
          </section>
        </div>
      )}

      {selectedAttachment && (
        <div
          className="fixed inset-0 z-40 flex items-center justify-center bg-black/70 p-4"
          onClick={() => setSelectedAttachment(null)}
        >
          <section
            className="askb-card max-h-[92vh] w-full max-w-6xl overflow-auto p-5"
            onClick={(event) => event.stopPropagation()}
          >
            <div className="flex items-center justify-between">
              <p className="text-xs uppercase tracking-[0.24em] text-text-muted">Viewer: {currentAttachment?.attachment_name || selectedAttachment.attachment_name}</p>
              <button
                type="button"
                className="rounded border border-border-glow/60 px-3 py-1 text-[10px] uppercase tracking-[0.16em] text-text-muted hover:text-text-primary"
                onClick={() => setSelectedAttachment(null)}
              >
                Schließen
              </button>
            </div>
            <div className="mt-3 rounded border border-border-glow/40 bg-bg-base/20 p-2">
              <p className="mb-2 text-xs text-text-muted break-all">
                Hash: {currentAttachment?.file_hash || selectedAttachment.file_hash} | Bestand: {currentAttachment?.existing_document_id || '—'} | Status:{' '}
                {currentAttachment?.is_duplicate ? 'Duplikat' : 'Neu'}
              </p>
              <p className="mb-2 text-xs text-text-muted">
                OCR: {currentAttachment?.ocr_status || 'queued'} | Klassifizierung: {currentAttachment?.extracted_classification || '—'}
              </p>
              {currentAttachment?.translation_text_de && (
                <p className="mb-2 text-xs text-text-muted break-all">
                  Übersetzung (DE): {clip(currentAttachment.translation_text_de, 320)}
                </p>
              )}
              {(blobQuery.isPending || blobQuery.isLoading) && <p className="text-xs text-text-muted">Lade Dokument…</p>}
              {blobQuery.isError && (
                <p className="text-xs text-warning">{attachmentBlobErrorText(blobQuery.error)}</p>
              )}
              {blobQuery.data && attachmentKind(currentAttachment || selectedAttachment) === 'image' && (
                <img src={blobQuery.data} alt={(currentAttachment || selectedAttachment).attachment_name} className="max-h-[70vh] w-auto" />
              )}
              {blobQuery.data && attachmentKind(currentAttachment || selectedAttachment) === 'pdf' && (
                <iframe title="attachment-viewer" src={blobQuery.data} className="h-[70vh] w-full" />
              )}
              {blobQuery.data && attachmentKind(currentAttachment || selectedAttachment) === 'other' && (
                <a className="text-sm text-accent-soft underline" href={blobQuery.data} target="_blank" rel="noreferrer">
                  Download / In neuem Tab öffnen
                </a>
              )}
              <div className="mt-2">
                <a
                  className="text-sm text-accent-soft underline"
                  href={emailStageApi.attachmentFileUrl(selectedAttachment.id)}
                  target="_blank"
                  rel="noreferrer"
                >
                  Original herunterladen
                </a>
              </div>
            </div>
          </section>
        </div>
      )}
    </div>
  )
}
