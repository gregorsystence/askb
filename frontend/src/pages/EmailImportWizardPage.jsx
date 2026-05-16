import { Fragment, useEffect, useMemo, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, contractorsApi, customersApi, emailStageApi } from '../lib/api'

const CLASSIFICATION_OPTIONS = [
  { value: 'stundenzettel_subunternehmer', label: 'Stundenzettel SU' },
  { value: 'stundenabrechnung_kunde', label: 'Stundenabrechnung Kunde' },
  { value: 'eingangsrechnung_subunternehmer', label: 'Eingangsrechnung SU' },
  { value: 'eingangsrechnung_lieferant', label: 'Eingangsrechnung Lieferant' },
  { value: 'mahnungseingang', label: 'Mahnungseingang' },
  { value: 'bestellung_kunde', label: 'Bestellung Kunde' },
  { value: 'scheine_subunternehmer', label: 'Scheine SU' },
  { value: 'sonstiges', label: 'Sonstiges' },
]

const ENTITY_OPTIONS = [
  { value: 'unknown', label: 'Unbekannt' },
  { value: 'subunternehmer', label: 'Subunternehmer' },
  { value: 'kunde', label: 'Kunde' },
  { value: 'lieferant', label: 'Lieferant' },
]
const MATCHING_STATUS_OPTIONS = [
  { value: 'needs_review', label: 'Pruefen' },
  { value: 'matched', label: 'Gematcht' },
  { value: 'unmatched', label: 'Offen' },
]
const UI_REVISION = 'email-stage-recovery-r2'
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
  if (classification === 'stundenzettel_subunternehmer') {
    return ['link_entity', 'create_subunternehmer']
  }
  if (classification === 'scheine_subunternehmer') {
    return ['mark_schein_processed', 'link_entity', 'create_subunternehmer']
  }
  if (classification === 'eingangsrechnung_subunternehmer') {
    return ['create_eingangsrechnung', 'link_entity', 'create_subunternehmer', 'create_lieferant']
  }
  if (classification === 'eingangsrechnung_lieferant') {
    return ['link_entity', 'create_lieferant']
  }
  if (classification === 'mahnungseingang') {
    return ['mark_mahnung', 'link_entity']
  }
  if (classification === 'stundenabrechnung_kunde') {
    return ['link_entity', 'create_kunde', 'create_kundenkontakt']
  }
  if (classification === 'bestellung_kunde') {
    return ['link_entity', 'create_kunde']
  }
  return ['link_entity', 'create_subunternehmer', 'create_kunde', 'create_lieferant']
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

function qualityBadgeClass(quality) {
  if (quality === 'green') return 'rounded px-1.5 py-0.5 text-[10px] bg-success/20 text-success'
  if (quality === 'yellow') return 'rounded px-1.5 py-0.5 text-[10px] bg-warning/20 text-warning'
  if (quality === 'red') return 'rounded px-1.5 py-0.5 text-[10px] bg-danger/20 text-danger'
  return 'rounded px-1.5 py-0.5 text-[10px] bg-bg-base/40 text-text-muted'
}

function attachmentBlobErrorText(err) {
  const status = err?.response?.status
  if (status === 404) {
    return 'Datei im Stage-Speicher nicht gefunden (404). Bitte "Fehlende Anhänge reparieren" ausführen.'
  }
  return err?.message || 'Viewer konnte nicht geladen werden.'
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
  const [attachmentsFor, setAttachmentsFor] = useState(null)
  const [expandedId, setExpandedId] = useState(null)
  const [selectedAttachment, setSelectedAttachment] = useState(null)
  const [runId, setRunId] = useState(null)
  const attachmentsSectionRef = useRef(null)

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
    onError: (err) => setNotice(`Start Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`),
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
    queryKey: ['email-stage-attachments', attachmentsFor],
    queryFn: () => emailStageApi.listAttachments(attachmentsFor),
    enabled: Boolean(attachmentsFor),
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
      qc.invalidateQueries({ queryKey: ['email-stage-research', expandedId] })
      qc.invalidateQueries({ queryKey: ['email-stage-action-events', expandedId] })
    },
    onError: (err) => setNotice(`Übernahme Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`),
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
      qc.invalidateQueries({ queryKey: ['email-stage-kpis'] })
    },
    onError: (err) => setNotice(`Batch-Commit Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`),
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

  useEffect(() => {
    if (attachmentsFor && attachmentsSectionRef.current) {
      attachmentsSectionRef.current.scrollIntoView({ behavior: 'smooth', block: 'start' })
    }
  }, [attachmentsFor])

  const items = listQuery.data?.items || []
  const contractors = contractorsQuery.data || []
  const customers = customersQuery.data || []
  const suppliers = suppliersQuery.data || []
  const entityOptionsByKind = useMemo(() => {
    return {
      subunternehmer: contractors.map((c) => ({ id: c.id, label: `${c.contractor_name} ${c.contractor_first_name || ''}`.trim() })),
      kunde: customers.map((c) => ({ id: c.id, label: c.company_name })),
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
  const recon = reconciliationQuery.data
  const cronState = cronStateQuery.data
  const kpis = kpiQuery.data
  const activeAttachmentRow = attachmentsFor ? items.find((row) => row.id === attachmentsFor) : null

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
            className="rounded border border-accent-soft/80 bg-accent-soft/10 px-4 py-2 text-xs uppercase tracking-[0.18em] text-text-primary"
            onClick={() =>
              batchCommitMutation.mutate({
                item_ids: items.map((row) => row.id),
                batch_size: 50,
                only_ready: true,
              })
            }
            disabled={!items.length || batchCommitMutation.isPending}
          >
            {batchCommitMutation.isPending ? 'Commit läuft …' : 'Batch-Commit (gefiltert)'}
          </button>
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
            {CLASSIFICATION_OPTIONS.map((opt) => (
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
              <col className="w-[8%]" />
              <col className="w-[16%]" />
              <col className="w-[14%]" />
              <col className="w-[16%]" />
              <col className="w-[8%]" />
              <col className="w-[11%]" />
              <col className="w-[8%]" />
              <col className="w-[11%]" />
              <col className="w-[8%]" />
              <col className="w-[10%]" />
            </colgroup>
            <thead className="text-text-muted uppercase tracking-[0.16em]">
              <tr>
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
              </tr>
            </thead>
            <tbody>
              {items.map((row) => {
                const entityChoices = entityOptionsByKind[row.entity_kind] || []
                const expanded = expandedId === row.id
                return (
                  <Fragment key={row.id}>
                    <tr
                      key={row.id}
                      className="border-b border-border-glow/40 align-top cursor-pointer hover:bg-bg-base/20"
                      onClick={() => setExpandedId(expanded ? null : row.id)}
                    >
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
                          {CLASSIFICATION_OPTIONS.map((opt) => (
                            <option key={opt.value} value={opt.value}>{opt.label}</option>
                          ))}
                        </select>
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
                        <div className="flex items-center gap-2">
                          <button
                            type="button"
                            className="rounded border border-border-glow/60 px-2 py-1 text-[10px] uppercase tracking-[0.16em] text-text-primary hover:bg-bg-base/40"
                            onClick={() => setAttachmentsFor(row.id)}
                          >
                            {row.attachment_count} Anhänge
                          </button>
                          {attachmentsFor === row.id && (
                            <span className="text-[10px] text-accent-soft">geöffnet</span>
                          )}
                        </div>
                      </td>
                    </tr>
                    {expanded && (
                      <tr className="border-b border-border-glow/20 bg-bg-base/20">
                        <td colSpan={10} className="px-3 py-3 text-xs">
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
                                    onClick={() =>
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
                                    }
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
                        </td>
                      </tr>
                    )}
                  </Fragment>
                )
              })}
              {!items.length && (
                <tr>
                  <td colSpan={10} className="px-2 py-3 text-sm text-text-muted">
                    Keine Stage-1 Einträge.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </section>

      {attachmentsFor && (
        <section ref={attachmentsSectionRef} className="askb-card w-full p-5">
          <div className="flex items-center justify-between gap-3">
            <p className="text-xs uppercase tracking-[0.24em] text-text-muted">Anhänge</p>
            <button
              type="button"
              className="rounded border border-border-glow/60 px-3 py-1 text-[10px] uppercase tracking-[0.16em] text-text-muted hover:text-text-primary"
              onClick={() => setAttachmentsFor(null)}
            >
              Schließen
            </button>
          </div>
          <div className="mt-3 space-y-2 text-xs">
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
                <p className="text-text-muted">
                  Link:{' '}
                  <a className="text-accent-soft underline" href={emailStageApi.attachmentFileUrl(a.id)} target="_blank" rel="noreferrer">
                    Datei öffnen
                  </a>
                </p>
                <p className="text-text-muted break-all">hash: {a.file_hash}</p>
                <p className="text-text-muted break-all">doc: {a.existing_document_id || '—'}</p>
                <p className="text-text-muted">OCR: {a.ocr_status} | Text leer: {a.text_is_empty ? 'ja' : 'nein'}</p>
                <p className="text-text-muted break-all">Klassifizierung-Hinweis: {a.extracted_classification || '—'}</p>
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
              <div className="space-y-1">
                <p className="text-text-muted">
                  Keine Anhänge gefunden.
                </p>
                {activeAttachmentRow?.attachment_count > 0 && (
                  <p className="text-warning">
                    Metadaten zeigen {activeAttachmentRow.attachment_count} Anhänge, aber keine Datei wurde im Stage-Speicher gefunden.
                    Bitte „Fehlende Anhänge reparieren“ ausführen.
                  </p>
                )}
              </div>
            )}
          </div>
        </section>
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
              <p className="text-xs uppercase tracking-[0.24em] text-text-muted">Viewer: {selectedAttachment.attachment_name}</p>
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
                Hash: {selectedAttachment.file_hash} | Bestand: {selectedAttachment.existing_document_id || '—'} | Status:{' '}
                {selectedAttachment.is_duplicate ? 'Duplikat' : 'Neu'}
              </p>
              {(blobQuery.isPending || blobQuery.isLoading) && <p className="text-xs text-text-muted">Lade Dokument…</p>}
              {blobQuery.isError && (
                <p className="text-xs text-warning">{attachmentBlobErrorText(blobQuery.error)}</p>
              )}
              {blobQuery.data && attachmentKind(selectedAttachment) === 'image' && (
                <img src={blobQuery.data} alt={selectedAttachment.attachment_name} className="max-h-[70vh] w-auto" />
              )}
              {blobQuery.data && attachmentKind(selectedAttachment) === 'pdf' && (
                <iframe title="attachment-viewer" src={blobQuery.data} className="h-[70vh] w-full" />
              )}
              {blobQuery.data && attachmentKind(selectedAttachment) === 'other' && (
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
