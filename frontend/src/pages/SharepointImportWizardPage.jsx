import { useEffect, useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { Card } from '../components/ui/Card'
import { ContractorReviewBoard } from '../components/import/ContractorReviewBoard'
import { contractorsApi, documentsApi, importApi } from '../lib/api'
import { formatDateDE, formatDateTimeDE } from '../lib/dateFormat'

function readError(err) {
  const detail = err?.response?.data?.detail
  if (detail && typeof detail === 'object') return detail
  return {
    code: 'UNKNOWN',
    detail: detail || err?.message || 'Unbekannter Fehler',
    hint: null,
    step: null,
  }
}

const STATUS_BADGE = {
  idle: 'border-border-glow/40 bg-bg-base/30 text-text-muted',
  extracting: 'border-warning/40 bg-warning/10 text-warning',
  reviewing: 'border-accent-soft/50 bg-accent-soft/10 text-accent-soft',
  committing: 'border-success/40 bg-success/10 text-success',
  done: 'border-success/40 bg-success/15 text-success',
  error: 'border-danger/40 bg-danger/10 text-danger',
}

function pdfInventoryStats(inv) {
  const list = Array.isArray(inv) ? inv : []
  const total = list.length
  const committed = list.filter((x) => x.sync === 'committed').length
  return { total, committed }
}

function PdfSyncCell({ row }) {
  const { total, committed } = pdfInventoryStats(row?.pdf_inventory)
  if (!total) return <span className="text-text-faint">—</span>
  return (
    <span
      className={committed === total ? 'font-medium text-success' : 'text-text-muted'}
      title={`${committed} PDF(s) bereits in Datenbank (${total} gesamt)`}
    >
      {committed}/{total}
    </span>
  )
}

function StageElapsed({ iso, label }) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (!iso) return undefined
    const id = window.setInterval(() => setNow(Date.now()), 450)
    return () => window.clearInterval(id)
  }, [iso])
  if (!iso) return null
  const started = Date.parse(iso)
  if (Number.isNaN(started)) return null
  const sec = Math.max(0, Math.floor((now - started) / 1000))
  return (
    <p className="text-xs text-warning">
      {label}: {sec}s (Live)
    </p>
  )
}

function secondsSinceIso(iso) {
  if (!iso) return null
  const parsed = Date.parse(iso)
  if (Number.isNaN(parsed)) return null
  return Math.max(0, Math.floor((Date.now() - parsed) / 1000))
}

function readJobQueue(jobState) {
  if (!jobState) return []
  return jobState.queue || jobState.contractors || []
}

export function SharepointImportWizardPage() {
  const [jobId, setJobId] = useState('')
  const [visor, setVisor] = useState(null)
  const [notice, setNotice] = useState('')
  const [preflightSnapshot, setPreflightSnapshot] = useState(null)
  const [skipCommittedSharepointFiles, setSkipCommittedSharepointFiles] = useState(false)
  const [forceFastJobPoll, setForceFastJobPoll] = useState(false)
  const [runningQueueIndex, setRunningQueueIndex] = useState(null)
  const queryClient = useQueryClient()

  const preflightMutation = useMutation({
    mutationFn: importApi.preflight,
    onMutate: () => {
      setVisor(null)
      setNotice('Preflight laeuft...')
    },
    onSuccess: (data) => {
      setPreflightSnapshot(data)
      setNotice('Preflight erfolgreich. Ordnerstruktur geladen.')
    },
    onError: (err) => {
      setNotice('')
      setVisor(readError(err))
    },
  })

  const createJobMutation = useMutation({
    mutationFn: importApi.createJob,
    onMutate: () => {
      setVisor(null)
      setNotice('Importjob wird erstellt...')
    },
    onSuccess: (data) => {
      setJobId(data.id)
      setNotice(`Importjob gestartet: ${data.id}`)
    },
    onError: (err) => {
      setNotice('')
      setVisor(readError(err))
    },
  })

  const jobQuery = useQuery({
    queryKey: ['wizard-import-job', jobId],
    queryFn: () => importApi.getJob(jobId),
    enabled: !!jobId,
    refetchInterval: () => {
      if (!jobId) return false
      const d = queryClient.getQueryData(['wizard-import-job', jobId])
      if (forceFastJobPoll) return 650
      if (!d) return 3000
      const extracting = readJobQueue(d).some((c) => c.status === 'extracting')
      if (d.current_step === 'extract' || extracting) return 650
      return 3000
    },
  })

  const pauseMutation = useMutation({
    mutationFn: () => importApi.pauseJob(jobId),
    onSuccess: () => {
      setVisor(null)
      setNotice('Job pausiert.')
      jobQuery.refetch()
    },
    onError: (err) => {
      setNotice('')
      setVisor(readError(err))
    },
  })

  const resumeMutation = useMutation({
    mutationFn: () => importApi.resumeJob(jobId),
    onSuccess: () => {
      setVisor(null)
      setNotice('Job fortgesetzt.')
      jobQuery.refetch()
    },
    onError: (err) => {
      setNotice('')
      setVisor(readError(err))
    },
  })

  const runContractorMutation = useMutation({
    mutationFn: ({ queueIndex, skipCommitted }) =>
      importApi.runContractor(jobId, queueIndex, { skipCommittedSharepointFiles: skipCommitted }),
    onMutate: ({ queueIndex }) => {
      setVisor(null)
      setRunningQueueIndex(queueIndex)
      setForceFastJobPoll(true)
      setNotice(`Contractor #${queueIndex + 1} wird verarbeitet (scan + extract)...`)
    },
    onSuccess: () => {
      setNotice('Contractor extrahiert. Bitte Felder im Review pruefen.')
      jobQuery.refetch()
      queryClient.invalidateQueries({ queryKey: ['wizard-candidates'] })
    },
    onError: (err) => {
      setNotice('')
      setVisor(readError(err))
    },
    onSettled: () => {
      setForceFastJobPoll(false)
      setRunningQueueIndex(null)
    },
  })

  const commitContractorMutation = useMutation({
    mutationFn: () => importApi.advanceJob(jobId),
    onMutate: () => {
      setVisor(null)
      setNotice('Commit fuer aktuellen Contractor laeuft...')
    },
    onSuccess: async (data) => {
      const stats = data?.last_commit_stats
      if (stats) {
        setNotice(
          `Commit abgeschlossen: ${stats.validated_committed_count || 0} committet, ${stats.auto_rejected_count || 0} auto-verworfen.`,
        )
      } else {
        setNotice('Contractor committet. Naechster Contractor steht bereit.')
      }
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['wizard-candidates'] }),
        queryClient.invalidateQueries({ queryKey: ['wizard-import-job', jobId] }),
      ])
      jobQuery.refetch()
    },
    onError: (err) => {
      setNotice('')
      setVisor(readError(err))
    },
  })

  const preview = preflightMutation.data || preflightSnapshot
  const job = jobQuery.data
  const previewContractors = preview?.contractors || []
  const queueContractors = readJobQueue(job)
  const currentContractorName = job?.current_contractor_name || null
  const currentContractorIndex = job?.current_contractor_index ?? -1
  const currentQueueRow =
    currentContractorIndex >= 0 ? queueContractors[currentContractorIndex] : null
  const currentMatchedContractorId = currentQueueRow?.matched_contractor_id ?? null
  const actionSet = new Set(job?.next_allowed_actions || [])
  const nextAction = job?.next_allowed_actions?.[0] || null
  const canRunCurrent = Boolean(jobId && actionSet.has('run_contractor'))
  const canCommit = Boolean(
    jobId && (actionSet.has('commit_contractor') || actionSet.has('validate_candidate')),
  )
  const canPause = Boolean(jobId && actionSet.has('pause_job'))
  const canResume = Boolean(jobId && actionSet.has('resume_job'))

  const candidatesQuery = useQuery({
    queryKey: ['wizard-candidates', jobId, currentContractorName],
    queryFn: () => importApi.listCandidates(jobId, currentContractorName),
    enabled: Boolean(jobId && currentContractorName),
    refetchInterval: () => {
      if (!jobId || !currentContractorName) return false
      const d = queryClient.getQueryData(['wizard-import-job', jobId])
      if (forceFastJobPoll) return 650
      if (!d) return 3000
      const extracting = readJobQueue(d).some((c) => c.status === 'extracting')
      if (d.current_step === 'extract' || extracting) return 650
      return 3000
    },
  })

  const matrixQuery = useQuery({
    queryKey: ['documents-matrix-footer'],
    queryFn: documentsApi.matrix,
    enabled: Boolean(jobId),
    staleTime: 60_000,
  })

  const docTypesQuery = useQuery({
    queryKey: ['document-types'],
    queryFn: documentsApi.documentTypes,
    staleTime: 60_000,
  })
  const docTypeLabelByCode = useMemo(() => {
    const map = new Map()
    for (const t of docTypesQuery.data || []) map.set(t.code, t.label_de)
    return map
  }, [docTypesQuery.data])

  const contractorsQuery = useQuery({
    queryKey: ['contractors-list'],
    queryFn: contractorsApi.list,
    staleTime: 60_000,
  })
  const allContractors = contractorsQuery.data || []

  const manualMatchMutation = useMutation({
    mutationFn: ({ folder_name, contractor_id }) =>
      importApi.manualMatch(jobId, folder_name, contractor_id),
    onSuccess: () => {
      setNotice('Folder manuell zugeordnet.')
      jobQuery.refetch()
    },
    onError: (err) => {
      setNotice('')
      setVisor(readError(err))
    },
  })

  const createAndAssignMutation = useMutation({
    mutationFn: async ({ folder_name, payload, autoPlay }) => {
      const created = await contractorsApi.create(payload)
      const matched = await importApi.manualMatch(
        jobId,
        folder_name,
        created.id,
      )
      if (autoPlay) {
        const queue = readJobQueue(matched)
        const idx = queue.findIndex(
          (c) => String(c.matched_contractor_id || '') === String(created.id),
        )
        if (idx >= 0) {
          await importApi.runContractor(jobId, idx, {
            skipCommittedSharepointFiles: false,
          })
        }
      }
      return created
    },
    onSuccess: (created) => {
      setNotice(`Contractor angelegt: ${created.contractor_name}`)
      contractorsQuery.refetch()
      jobQuery.refetch()
    },
    onError: (err) => {
      setNotice('')
      setVisor(readError(err))
    },
  })

  const totalPdfs = useMemo(
    () => previewContractors.reduce((sum, c) => sum + (c.pdf_count || 0), 0),
    [previewContractors],
  )
  const queuedPdfs = useMemo(
    () => queueContractors.reduce((sum, c) => sum + (c.pdf_count || 0), 0),
    [queueContractors],
  )
  const candidates = candidatesQuery.data || []
  const isPaused = job?.job?.status === 'rejected'
  const stepStatus = buildStepStatus({ preview, job, isPaused })
  const stageEvents = (job?.file_stage_events || []).slice().reverse()
  const extractedPreview = job?.current_file_extracted_preview || null
  const currentFile = job?.current_file || null
  const unresolvedCount = Number(job?.review_unresolved_count || 0)
  const latestStageEvent = stageEvents[0] || null
  const sinceStageSec = secondsSinceIso(job?.current_file_stage_started_at)
  const sinceStateUpdateSec = secondsSinceIso(job?.last_state_updated_at)
  const staleWarn =
    sinceStateUpdateSec != null &&
    ((job?.current_step === 'extract' && sinceStateUpdateSec > 45) ||
      (job?.current_step === 'commit' && sinceStateUpdateSec > 30))

  const queueContractorUuidSet = useMemo(() => {
    const ids = queueContractors
      .map((c) => c.matched_contractor_id)
      .filter(Boolean)
      .map(String)
    return new Set(ids)
  }, [queueContractors])

  const matrixRowsFiltered = useMemo(() => {
    const rows = matrixQuery.data?.rows
    if (!rows) return []
    if (!queueContractorUuidSet.size) return rows.slice(0, 36)
    return rows.filter((r) => queueContractorUuidSet.has(String(r.contractor_id)))
  }, [matrixQuery.data, queueContractorUuidSet])

  function handleHeroAction() {
    if (!jobId) {
      if (!preview) {
        preflightMutation.mutate()
      } else {
        createJobMutation.mutate()
      }
      return
    }
    if (nextAction === 'resume_job') return resumeMutation.mutate()
    if (nextAction === 'pause_job') return pauseMutation.mutate()
    if (nextAction === 'run_contractor') {
      const idx =
        currentContractorIndex >= 0 ? currentContractorIndex : 0
      return runContractorMutation.mutate({
        queueIndex: idx,
        skipCommitted: skipCommittedSharepointFiles,
      })
    }
    if (nextAction === 'commit_contractor') {
      return commitContractorMutation.mutate()
    }
    if (nextAction === 'validate_candidate') {
      return commitContractorMutation.mutate()
    }
    if (nextAction === 'merge_pages') {
      setNotice('Bitte zwei oder mehr Karten im Review-Board auswaehlen und "Seiten zusammenfuehren" klicken.')
      return
    }
  }

  const heroLabel = !jobId
    ? !preview
      ? '1) Preflight ausfuehren'
      : '2) Job starten'
    : nextAction === 'validate_candidate'
      ? 'Contractor committen (offene Kandidaten verwerfen)'
      : job?.next_action_label || 'Status wird geladen...'

  const heroEnabled =
    !jobId
      ? !preflightMutation.isPending && !createJobMutation.isPending
      : (job?.next_allowed_actions?.length || 0) > 0

  return (
    <div className="flex flex-col gap-6">
      <header>
        <p className="text-xs uppercase tracking-[0.32em] text-text-muted">
          Import / Inbox
        </p>
        <h1 className="mt-2 font-display text-3xl tracking-[0.16em] uppercase">
          Subunternehmer- und Scheineimport (SharePoint)
        </h1>
        <p className="mt-2 text-sm text-text-muted">
          Ablauf: Preflight - Queue + Job - Pro Contractor: Extract + Review (mit
          Merge) - Commit. Alle drei Tabellen werden befuellt: documents,
          document_types, contractor_document_requirements.
        </p>
      </header>

      <section className="askb-card border-accent-soft/40 bg-accent-soft/5 p-5">
        <p className="text-[10px] uppercase tracking-[0.22em] text-text-faint">
          Jetzt zu tun
        </p>
        <h2 className="mt-1 text-2xl font-display tracking-[0.14em] uppercase">
          {heroLabel}
        </h2>
        <p className="mt-2 text-xs text-text-muted">
          {job?.message ||
            (preview
              ? 'Job kann gestartet werden. Anschliessend pro Contractor auf "Play" in der Tabelle klicken.'
              : 'Verzeichnis pruefen und Contractor-Ordner auflisten.')}
        </p>
        <div className="mt-3 flex flex-wrap gap-2">
          <button
            type="button"
            className={`rounded px-5 py-2.5 text-sm uppercase tracking-[0.18em] ${heroEnabled ? 'bg-accent-soft text-text-primary hover:bg-accent-soft/80' : 'bg-bg-elev text-text-faint cursor-not-allowed'}`}
            disabled={!heroEnabled}
            onClick={handleHeroAction}
          >
            {heroLabel}
          </button>
          {jobId && canPause && (
            <button
              type="button"
              className="rounded border border-warning/50 px-3 py-2 text-xs uppercase tracking-[0.18em] text-warning hover:bg-warning/10"
              onClick={() => pauseMutation.mutate()}
              disabled={pauseMutation.isPending}
            >
              Pausieren
            </button>
          )}
          {jobId && canResume && (
            <button
              type="button"
              className="rounded border border-success/50 px-3 py-2 text-xs uppercase tracking-[0.18em] text-success hover:bg-success/10"
              onClick={() => resumeMutation.mutate()}
              disabled={resumeMutation.isPending}
            >
              Fortsetzen
            </button>
          )}
          <Link
            to="/inbox"
            className="rounded border border-border-glow px-3 py-2 text-xs uppercase tracking-[0.18em] text-text-muted hover:bg-bg-base/40"
          >
            Zurueck zum Launcher
          </Link>
        </div>

        {notice && (
          <p className="mt-3 rounded border border-success/30 bg-success/10 px-3 py-2 text-xs text-success">
            {notice}
          </p>
        )}
      </section>

      <Card title="4-Step Ablauf">
        <div className="grid gap-3 md:grid-cols-4">
          <StepChip
            label="1) Preflight"
            status={stepStatus.preflight}
            detail={preview ? 'Quelle geprueft' : 'Ausstehend'}
          />
          <StepChip
            label="2) Queue + Job"
            status={stepStatus.job}
            detail={jobId ? 'Job aktiv' : 'Noch nicht gestartet'}
          />
          <StepChip
            label="3) Extract + Review"
            status={stepStatus.extractReview}
            detail={job?.current_step || 'idle'}
          />
          <StepChip
            label="4) Commit + Next"
            status={stepStatus.commitNext}
            detail={job?.current_step === 'done' ? 'Fertig' : 'Offen'}
          />
        </div>
      </Card>

      <section className="askb-card p-5">
        <p className="text-xs uppercase tracking-[0.24em] text-text-muted">
          Verzeichnis und Queue
        </p>
        <p className="mt-2 text-sm text-text-muted">
          Gefundene Contractor-Ordner: {preview?.contractor_count || previewContractors.length} | Gefundene PDFs: {totalPdfs} | Queue: {preview?.queue_count || job?.total_contractors || queueContractors.length} | Ausgeschlossen ohne Match: {preview?.excluded_unmatched_count || job?.excluded_unmatched_count || 0} | Ausgeschlossen leer: {preview?.excluded_empty_count || job?.excluded_empty_count || 0} | Queue-PDFs: {queuedPdfs}
        </p>
        {jobId && (
          <label className="mt-3 flex max-w-2xl cursor-pointer items-start gap-2 text-xs text-text-muted">
            <input
              type="checkbox"
              className="accent-accent-soft mt-0.5"
              checked={skipCommittedSharepointFiles}
              onChange={(e) => setSkipCommittedSharepointFiles(e.target.checked)}
            />
            <span>
              Bereits importierte Dateien nicht erneut extrahieren (Ueberspringt PDFs mit gespeicherter
              SharePoint-Item-ID fuer den zugeordneten Contractor).
            </span>
          </label>
        )}

        <div className="mt-3 overflow-x-auto">
          <table className="min-w-[1200px] w-full border-collapse text-sm">
            <thead className="bg-bg-elev/60 text-text-muted">
              <tr className="border-b border-border-glow text-[10px] uppercase tracking-[0.2em]">
                <th className="px-3 py-2 text-left">#</th>
                <th className="px-3 py-2 text-left">Contractor-Ordner</th>
                <th className="px-3 py-2 text-left">Match</th>
                <th className="px-3 py-2 text-left">PDFs</th>
                <th className="px-3 py-2 text-left">In DB</th>
                <th className="px-3 py-2 text-left">Status</th>
                <th className="px-3 py-2 text-left">Dateien</th>
                <th className="px-3 py-2 text-left">Aktion</th>
              </tr>
            </thead>
            <tbody>
              {jobId
                ? queueContractors.map((c, qIdx) => (
                    <QueueRow
                      key={c.item_id}
                      index={qIdx}
                      row={c}
                      isCurrent={qIdx === currentContractorIndex}
                      onPlay={() =>
                        runContractorMutation.mutate({
                          queueIndex: qIdx,
                          skipCommitted: skipCommittedSharepointFiles,
                        })
                      }
                      disabled={
                        commitContractorMutation.isPending ||
                        isPaused ||
                        c.status === 'done' ||
                        c.status === 'extracting' ||
                        (runningQueueIndex === qIdx && runContractorMutation.isPending)
                      }
                    />
                  ))
                : previewContractors.map((c, idx) => (
                    <PreviewRow key={c.item_id} index={idx} row={c} />
                  ))}
              {!jobId && !previewContractors.length && (
                <tr>
                  <td className="px-3 py-3 text-xs text-text-muted" colSpan={8}>
                    Noch keine Preflight-Daten geladen.
                  </td>
                </tr>
              )}
              {jobId && !queueContractors.length && (
                <tr>
                  <td className="px-3 py-3 text-xs text-text-muted" colSpan={8}>
                    Keine Contractors in der Queue.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </section>

      {jobId && (
        <section className="askb-card p-5">
          <p className="text-xs uppercase tracking-[0.24em] text-text-muted">
            Aktuelle Datei / Live-Status
          </p>
          <div className="mt-2 grid gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6">
            <Metric label="Datei" value={currentFile?.name || '—'} />
            <Metric label="Stage" value={currentFile?.stage || '—'} />
            <Metric
              label="Datei Nr."
              value={
                currentFile?.total != null && Number(currentFile.total) > 0
                  ? `${(currentFile?.index ?? 0) + 1} / ${currentFile.total}`
                  : job?.current_contractor_progress || '—'
              }
            />
            <Metric
              label="Stage seit (ISO)"
              value={formatDateTimeDE(job?.current_file_stage_started_at)}
            />
            <Metric label="Extraktions-Start" value={formatDateTimeDE(job?.extraction_started_at)} />
            <Metric label="Temp-Datei" value={job?.current_file_temp_path || '—'} />
          </div>
          <div className="mt-3 flex flex-wrap gap-4">
            <StageElapsed label="aktuelle Phase" iso={job?.current_file_stage_started_at} />
            <StageElapsed label="seit State-Update" iso={job?.last_state_updated_at} />
          </div>
          <p className="mt-3 text-xs text-text-muted">
            {currentFile?.message || 'Noch keine Dateiverarbeitung gestartet.'}
          </p>
          {latestStageEvent && (
            <p className="mt-2 rounded border border-border-glow/50 bg-bg-base/30 px-3 py-2 text-xs text-text-primary">
              Letztes Event: <span className="text-text-muted">{latestStageEvent.stage}</span> —{' '}
              {latestStageEvent.message}
            </p>
          )}
          {unresolvedCount > 0 && job?.current_step === 'commit' && (
            <p className="mt-2 text-xs text-warning">
              Commit laeuft mit Auto-Reject: {unresolvedCount} unvalidierte Kandidaten werden verworfen.
            </p>
          )}
          {staleWarn && (
            <p className="mt-2 text-xs text-danger">
              Kein Fortschritt seit {sinceStateUpdateSec}s. Bitte Stage-Protokoll pruefen.
            </p>
          )}
          {sinceStageSec != null && sinceStageSec > 40 && job?.current_step === 'extract' && (
            <p className="mt-2 text-xs text-warning">
              Aktuelle Datei haengt seit {sinceStageSec}s in derselben Stage.
            </p>
          )}
          {(queueContractors.some((c) => c.status === 'extracting') ||
            job?.current_step === 'extract' ||
            forceFastJobPoll) && (
            <p className="mt-2 text-xs text-warning">
              Vision-OCR kann pro Datei zehn bis dreißig Sekunden dauern. Bitte dieselbe Queue-Zeile
              nicht erneut starten, solange der Status &quot;extracting&quot; ist.
            </p>
          )}
        </section>
      )}

      {jobId && (
        <section className="askb-card p-5">
          <p className="text-xs uppercase tracking-[0.24em] text-text-muted">
            Extrahierte Felder (aktuelle Datei)
          </p>
          <div className="mt-2 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <Metric
              label="Schein-Typ"
              value={
                docTypeLabelByCode.get(extractedPreview?.document_type_code) ||
                extractedPreview?.document_type_code ||
                '—'
              }
            />
            <Metric label="Ausstellungsdatum" value={formatDateDE(extractedPreview?.issue_date)} />
            <Metric label="Ablaufdatum" value={formatDateDE(extractedPreview?.expiry_date)} />
            <Metric label="Scheinnummer" value={extractedPreview?.schein_number || '—'} />
            <Metric label="Confidence" value={String(extractedPreview?.confidence ?? '—')} />
            <Metric
              label="Flags"
              value={
                Array.isArray(extractedPreview?.flags)
                  ? extractedPreview.flags.join(', ') || '—'
                  : '—'
              }
            />
          </div>
        </section>
      )}

      {jobId && (job?.excluded_unmatched?.length || 0) > 0 && (
        <section className="askb-card border-warning/40 bg-warning/5 p-5">
          <div className="flex items-center justify-between">
            <div>
              <p className="text-xs uppercase tracking-[0.24em] text-text-muted">
                Nicht zugeordnete Ordner ({job.excluded_unmatched.length})
              </p>
              <p className="mt-1 text-sm text-text-muted">
                Diese SharePoint-Ordner konnten keinem aktiven Contractor zugeordnet
                werden. Vorschlaege darunter klicken, um manuell zuzuordnen.
              </p>
            </div>
          </div>
          <div className="mt-3 grid gap-3 lg:grid-cols-2">
            {job.excluded_unmatched.map((f) => (
              <UnmatchedFolderCard
                key={f.name}
                folder={f}
                contractors={allContractors}
                onAssign={(contractorId) =>
                  manualMatchMutation.mutate({
                    folder_name: f.name,
                    contractor_id: contractorId,
                  })
                }
                onCreate={(payload, autoPlay) =>
                  createAndAssignMutation.mutate({
                    folder_name: f.name,
                    payload,
                    autoPlay,
                  })
                }
                isPending={
                  manualMatchMutation.isPending || createAndAssignMutation.isPending
                }
              />
            ))}
          </div>
        </section>
      )}

      {jobId && currentContractorName && (
        <ContractorReviewBoard
          jobId={jobId}
          contractorId={currentMatchedContractorId}
          contractorName={currentContractorName}
          candidates={candidates}
          onMutated={async () => {
            await Promise.all([
              queryClient.invalidateQueries({ queryKey: ['wizard-candidates'] }),
              queryClient.invalidateQueries({ queryKey: ['wizard-import-job', jobId] }),
            ])
            candidatesQuery.refetch()
            jobQuery.refetch()
          }}
          onCommit={() => commitContractorMutation.mutate()}
          canCommit={canCommit}
        />
      )}

      {jobId && matrixQuery.data && (
        <section className="askb-card max-h-[22rem] overflow-auto p-5">
          <p className="text-xs uppercase tracking-[0.24em] text-text-muted">
            Dokumenten-Matrix (Queue-Contractors)
          </p>
          <p className="mt-1 text-[11px] text-text-muted">
            Abgleich importierter / fehlender Typen fuer die Contractor in dieser Job-Queue (
            {matrixRowsFiltered.length} Zeilen).
          </p>
          <table className="mt-3 w-full border-collapse text-[10px]">
            <thead className="sticky top-0 bg-bg-elev/90 text-text-muted uppercase tracking-[0.16em]">
              <tr>
                <th className="border-b border-border-glow px-2 py-1 text-left">Contractor</th>
                {(matrixQuery.data.document_types || []).map((dt) => (
                  <th
                    key={dt.code}
                    className="border-b border-border-glow px-1 py-1 text-center"
                    title={dt.label_de}
                  >
                    <span className="inline-block max-w-[3.25rem] truncate align-bottom">
                      {dt.label_de}
                    </span>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {matrixRowsFiltered.map((row) => (
                <tr key={row.contractor_id} className="border-b border-border-glow/40">
                  <td className="px-2 py-1 text-[11px] text-text-primary">
                    {row.contractor_name} {row.contractor_first_name || ''}
                  </td>
                  {(matrixQuery.data.document_types || []).map((dt) => {
                    const cell = row.cells?.[dt.code]
                    const ok = cell?.present
                    return (
                      <td
                        key={dt.code}
                        className={`px-1 py-1 text-center ${ok ? 'text-success' : 'text-danger'}`}
                      >
                        {ok ? '✓' : '–'}
                      </td>
                    )
                  })}
                </tr>
              ))}
            </tbody>
          </table>
          {!matrixRowsFiltered.length && (
            <p className="mt-3 text-xs text-text-muted">Keine Matrix-Zeilen (oder noch laden).</p>
          )}
        </section>
      )}

      {jobId && (
        <section className="askb-card p-5">
          <p className="text-xs uppercase tracking-[0.24em] text-text-muted">
            Stage-Protokoll (letzte Ereignisse)
          </p>
          <div className="mt-3 space-y-2">
            {stageEvents.slice(0, 15).map((evt, i) => (
              <div
                key={`${evt.timestamp}-${i}`}
                className="rounded border border-border-glow/60 bg-bg-base/30 px-3 py-2 text-xs"
              >
                <span className={evt.is_error ? 'text-danger' : 'text-success'}>
                  {evt.stage}
                </span>{' '}
                <span className="text-text-muted">{evt.file_name || '—'}</span>{' '}
                <span className="text-text-primary">{evt.message}</span>
              </div>
            ))}
            {!stageEvents.length && (
              <p className="text-xs text-text-muted">
                Noch keine Stage-Ereignisse vorhanden.
              </p>
            )}
          </div>
        </section>
      )}

      {visor && (
        <section className="askb-card border-danger/40 bg-danger/10 p-5">
          <p className="text-xs uppercase tracking-[0.24em] text-danger">Fehler-Visor</p>
          <p className="mt-2 text-sm text-danger">{visor.detail}</p>
          <div className="mt-3 grid gap-2 text-xs text-danger sm:grid-cols-3">
            <div>
              <span className="text-text-faint">Code:</span> {visor.code || '—'}
            </div>
            <div>
              <span className="text-text-faint">Step:</span> {visor.step || '—'}
            </div>
            <div>
              <span className="text-text-faint">Hint:</span> {visor.hint || '—'}
            </div>
          </div>
        </section>
      )}
    </div>
  )
}

function PreviewRow({ index, row }) {
  const sourceBadge = row.match_source ? (
    <span className="ml-1 rounded border border-border-glow/30 px-1.5 py-0.5 text-[9px] uppercase tracking-[0.18em] text-text-muted">
      {row.match_source}
      {typeof row.match_score === 'number'
        ? ` ${row.match_score.toFixed(2)}`
        : ''}
    </span>
  ) : null
  return (
    <tr className="border-b border-border-glow/50 align-top">
      <td className="px-3 py-2 text-xs text-text-faint">{index + 1}</td>
      <td className="px-3 py-2">{row.name}</td>
      <td className="px-3 py-2 text-xs">
        {row.matched ? (
          <>
            Ja ({row.matched_contractor_name || 'Contractor'})
            {sourceBadge}
          </>
        ) : (
          <>
            Nein
            {Array.isArray(row.match_candidates) && row.match_candidates.length > 0 && (
              <div className="mt-1 space-y-0.5 text-[10px] text-text-muted">
                {row.match_candidates.slice(0, 3).map((c) => (
                  <div key={c.id}>
                    {c.name}{' '}
                    <span className="text-text-faint">
                      ({c.score.toFixed(2)})
                    </span>
                  </div>
                ))}
              </div>
            )}
          </>
        )}
      </td>
      <td className="px-3 py-2">{row.pdf_count}</td>
      <td className="px-3 py-2 text-xs">
        <PdfSyncCell row={row} />
      </td>
      <td className="px-3 py-2 text-xs">
        {row.in_queue ? (
          <span className="text-success">In Queue</span>
        ) : row.excluded_reason === 'unmatched' ? (
          <span className="text-danger">Ausgeschlossen: kein Match</span>
        ) : (
          <span className="text-text-muted">Ausgeschlossen: keine PDFs</span>
        )}
      </td>
      <td className="px-3 py-2 text-xs text-text-muted">
        {(row.pdf_files || []).join(', ') || 'Keine PDF gefunden'}
      </td>
      <td className="px-3 py-2 text-xs text-text-faint">
        {row.excluded_reason === 'unmatched'
          ? 'Job starten und manuell zuordnen'
          : 'Erst Job starten'}
      </td>
    </tr>
  )
}

function QueueRow({ index, row, isCurrent, onPlay, disabled }) {
  const status = row.status || 'idle'
  const statusCls = STATUS_BADGE[status] || STATUS_BADGE.idle
  return (
    <tr
      className={`border-b border-border-glow/50 align-top ${isCurrent ? 'bg-warning/10' : ''}`}
    >
      <td className="px-3 py-2 text-xs text-text-faint">{index + 1}</td>
      <td className="px-3 py-2">
        <span className={isCurrent ? 'font-semibold text-text-primary' : ''}>
          {row.name}
        </span>
        {isCurrent && (
          <span className="ml-2 rounded border border-warning/40 bg-warning/10 px-1.5 py-0.5 text-[10px] uppercase tracking-[0.18em] text-warning">
            Aktiv
          </span>
        )}
      </td>
      <td className="px-3 py-2 text-xs">
        {row.matched_contractor_name || row.name}
      </td>
      <td className="px-3 py-2">{row.pdf_count}</td>
      <td className="px-3 py-2 text-xs">
        <PdfSyncCell row={row} />
      </td>
      <td className="px-3 py-2 text-xs">
        <span className={`inline-flex rounded border px-2 py-0.5 text-[10px] uppercase tracking-[0.18em] ${statusCls}`}>
          {status}
        </span>
      </td>
      <td className="px-3 py-2 text-xs text-text-muted">
        {(row.pdf_files || []).join(', ') || 'Keine PDF gefunden'}
      </td>
      <td className="px-3 py-2">
        <button
          type="button"
          className={`rounded border px-3 py-1.5 text-xs uppercase tracking-[0.18em] ${disabled || status === 'done' ? 'border-border-glow/30 text-text-faint opacity-50 cursor-not-allowed' : 'border-accent-soft/60 bg-accent-soft/10 text-text-primary hover:bg-accent-soft/20'}`}
          disabled={disabled || status === 'done' || status === 'extracting'}
          onClick={onPlay}
        >
          {status === 'done' ? 'Fertig' : status === 'reviewing' ? 'Re-Extract' : 'Play'}
        </button>
      </td>
    </tr>
  )
}

function parseFolderNameToParts(folderName) {
  if (!folderName) return { name: '', firstName: '' }
  const raw = String(folderName).trim()
  const cleaned = raw.replace(/[_\-]+/g, ' ').replace(/\s+/g, ' ').trim()
  if (!cleaned) return { name: '', firstName: '' }
  const parts = cleaned.split(' ')
  if (parts.length === 1) return { name: parts[0], firstName: '' }
  return { name: parts[0], firstName: parts.slice(1).join(' ') }
}

function UnmatchedFolderCard({ folder, contractors, onAssign, onCreate, isPending }) {
  const [selectedId, setSelectedId] = useState('')
  const [createOpen, setCreateOpen] = useState(false)
  const initialParts = useMemo(
    () => parseFolderNameToParts(folder?.name),
    [folder?.name],
  )
  const [newName, setNewName] = useState(initialParts.name)
  const [newFirstName, setNewFirstName] = useState(initialParts.firstName)
  const [autoPlay, setAutoPlay] = useState(true)
  useEffect(() => {
    setNewName(initialParts.name)
    setNewFirstName(initialParts.firstName)
  }, [initialParts.name, initialParts.firstName])
  const candidates = Array.isArray(folder.match_candidates)
    ? folder.match_candidates
    : []
  const sortedContractors = useMemo(() => {
    const arr = (contractors || []).slice()
    arr.sort((a, b) => {
      const an = `${a.contractor_name || ''} ${a.contractor_first_name || ''}`.toLowerCase()
      const bn = `${b.contractor_name || ''} ${b.contractor_first_name || ''}`.toLowerCase()
      return an.localeCompare(bn)
    })
    return arr
  }, [contractors])

  return (
    <div className="rounded border border-warning/40 bg-bg-base/30 p-3">
      <p className="text-sm text-text-primary break-words">{folder.name}</p>
      <p className="mt-1 text-[11px] text-text-muted">
        {folder.pdf_count} PDF{folder.pdf_count === 1 ? '' : 's'}
      </p>

      {candidates.length > 0 && (
        <div className="mt-3 space-y-1">
          <p className="text-[10px] uppercase tracking-[0.18em] text-text-faint">
            Top-Vorschlaege
          </p>
          {candidates.map((c) => (
            <button
              key={c.id}
              type="button"
              className="flex w-full items-center justify-between gap-3 rounded border border-accent-soft/40 bg-accent-soft/5 px-3 py-1.5 text-xs hover:bg-accent-soft/15"
              onClick={() => onAssign(c.id)}
              disabled={isPending}
            >
              <span className="text-text-primary">{c.name}</span>
              <span className="text-[10px] uppercase tracking-[0.18em] text-text-muted">
                Score: {c.score.toFixed(2)}
              </span>
            </button>
          ))}
        </div>
      )}

      <div className="mt-3 grid gap-2">
        <p className="text-[10px] uppercase tracking-[0.18em] text-text-faint">
          Manuell zuordnen
        </p>
        <select
          className="askb-input py-1.5 text-xs"
          value={selectedId}
          onChange={(e) => setSelectedId(e.target.value)}
        >
          <option value="">- Contractor waehlen -</option>
          {sortedContractors.map((c) => (
            <option key={c.id} value={c.id}>
              {c.contractor_name} {c.contractor_first_name || ''}
            </option>
          ))}
        </select>
        <button
          type="button"
          className={`rounded border px-3 py-1.5 text-xs uppercase tracking-[0.18em] ${selectedId && !isPending ? 'border-success/60 bg-success/10 text-success hover:bg-success/20' : 'border-border-glow/30 text-text-faint opacity-50 cursor-not-allowed'}`}
          disabled={!selectedId || isPending}
          onClick={() => onAssign(selectedId)}
        >
          Diesen Contractor zuordnen
        </button>
      </div>

      <div className="mt-4 border-t border-border-glow/40 pt-3">
        {!createOpen ? (
          <button
            type="button"
            className="rounded border border-accent-soft/60 bg-accent-soft/10 px-3 py-1.5 text-xs uppercase tracking-[0.18em] text-text-primary hover:bg-accent-soft/20"
            onClick={() => setCreateOpen(true)}
            disabled={isPending}
          >
            Neuer Contractor aus diesem Ordner
          </button>
        ) : (
          <div className="grid gap-2">
            <p className="text-[10px] uppercase tracking-[0.18em] text-text-faint">
              Neuer Contractor anlegen
            </p>
            <div className="grid gap-2 sm:grid-cols-2">
              <label className="flex flex-col gap-1">
                <span className="text-[10px] uppercase tracking-[0.18em] text-text-muted">
                  Nachname
                </span>
                <input
                  className="askb-input py-1.5 text-xs"
                  value={newName}
                  maxLength={255}
                  onChange={(e) => setNewName(e.target.value)}
                />
              </label>
              <label className="flex flex-col gap-1">
                <span className="text-[10px] uppercase tracking-[0.18em] text-text-muted">
                  Vorname
                </span>
                <input
                  className="askb-input py-1.5 text-xs"
                  value={newFirstName}
                  maxLength={255}
                  onChange={(e) => setNewFirstName(e.target.value)}
                />
              </label>
            </div>
            <label className="flex items-center gap-2 text-[11px] text-text-muted">
              <input
                type="checkbox"
                checked={autoPlay}
                onChange={(e) => setAutoPlay(e.target.checked)}
              />
              Direkt PDF-Extraktion starten (Play nach Anlage)
            </label>
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                className={`rounded border px-3 py-1.5 text-xs uppercase tracking-[0.18em] ${newName.trim() && !isPending ? 'border-success/60 bg-success/10 text-success hover:bg-success/20' : 'border-border-glow/30 text-text-faint opacity-50 cursor-not-allowed'}`}
                disabled={!newName.trim() || isPending}
                onClick={() => {
                  onCreate?.(
                    {
                      contractor_name: newName.trim(),
                      contractor_first_name: newFirstName.trim() || null,
                      contractor_active: true,
                    },
                    autoPlay,
                  )
                }}
              >
                Anlegen und zuordnen
              </button>
              <button
                type="button"
                className="rounded border border-border-glow/60 px-3 py-1.5 text-xs uppercase tracking-[0.18em] text-text-muted hover:border-accent-soft/60 hover:text-text-primary"
                onClick={() => setCreateOpen(false)}
                disabled={isPending}
              >
                Abbrechen
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}

function buildStepStatus({ preview, job, isPaused }) {
  if (!preview) {
    return {
      preflight: 'active',
      job: 'pending',
      extractReview: 'pending',
      commitNext: 'pending',
    }
  }
  if (!job) {
    return {
      preflight: 'done',
      job: 'active',
      extractReview: 'pending',
      commitNext: 'pending',
    }
  }
  if (isPaused) {
    return {
      preflight: 'done',
      job: 'blocked',
      extractReview: 'blocked',
      commitNext: 'blocked',
    }
  }
  const step = job.current_step
  if (step === 'scan' || step === 'extract' || step === 'review') {
    return {
      preflight: 'done',
      job: 'done',
      extractReview: 'active',
      commitNext: 'pending',
    }
  }
  if (step === 'commit') {
    return {
      preflight: 'done',
      job: 'done',
      extractReview: 'done',
      commitNext: 'active',
    }
  }
  if (step === 'done') {
    return {
      preflight: 'done',
      job: 'done',
      extractReview: 'done',
      commitNext: 'done',
    }
  }
  return {
    preflight: 'done',
    job: 'done',
    extractReview: 'active',
    commitNext: 'pending',
  }
}

function StepChip({ label, detail, status }) {
  const cls =
    status === 'done'
      ? 'border-success/40 bg-success/10 text-success'
      : status === 'active'
        ? 'border-warning/60 bg-warning/15 text-warning'
        : status === 'blocked'
          ? 'border-danger/40 bg-danger/10 text-danger'
          : 'border-border-glow/60 bg-bg-base/30 text-text-muted'
  return (
    <div className={`rounded border px-3 py-3 ${cls}`}>
      <p className="text-[10px] uppercase tracking-[0.2em]">{label}</p>
      <p className="mt-1 text-xs">{detail}</p>
    </div>
  )
}

function Metric({ label, value }) {
  return (
    <div className="rounded border border-border-glow bg-bg-base/40 px-3 py-3">
      <p className="text-[10px] uppercase tracking-[0.22em] text-text-faint">{label}</p>
      <p className="mt-2 text-sm text-text-primary break-all">{value}</p>
    </div>
  )
}
