import { formatEuroDE } from '../../lib/currencyFormat'

function clipIban(iban) {
  const t = String(iban || '').replace(/\s+/g, '')
  if (t.length <= 12) return t || '—'
  return `${t.slice(0, 4)}…${t.slice(-4)}`
}

function clipText(text, max = 60) {
  const t = String(text || '').trim()
  if (!t) return '—'
  return t.length <= max ? t : `${t.slice(0, max)}…`
}

export function PaymentsBatchStatusPanel({
  runId,
  runStatus,
  queueStats,
  progress,
  progressPct,
  liveLog,
  items,
  queueErrors,
  currentProcessingQueueId,
  batchRunTop,
  stageListLimit,
  activeRunCount = 0,
  onPauseRun,
  onResumeRun,
  onStopRun,
  onCancelAllRunning,
  runControlsBusy = false,
}) {
  const canStop = Boolean(runId && ['running', 'paused'].includes(String(runStatus || '')))
  return (
    <div className="text-xs text-text-muted">
      <p className="text-xs uppercase tracking-[0.18em] text-text-primary">Batch — Bankzahlungen (BB)</p>
      <p className="mt-1 text-[10px] text-text-faint">Nur Live-Log des aktiven Runs — keine Queue-Vorschau</p>
      <div className="mt-2 flex flex-wrap gap-2">
        {canStop && (
          <button
            type="button"
            className="rounded border border-danger/60 bg-danger/10 px-3 py-1.5 text-[10px] uppercase tracking-wider text-danger disabled:opacity-40"
            disabled={runControlsBusy}
            onClick={() => onStopRun?.()}
          >
            Run stoppen
          </button>
        )}
        {runStatus === 'running' && (
          <button
            type="button"
            className="rounded border border-border-glow/70 px-3 py-1.5 text-[10px] uppercase tracking-wider text-text-primary disabled:opacity-40"
            disabled={runControlsBusy || !runId}
            onClick={() => onPauseRun?.()}
          >
            Pause
          </button>
        )}
        {runStatus === 'paused' && (
          <button
            type="button"
            className="rounded border border-border-glow/70 px-3 py-1.5 text-[10px] uppercase tracking-wider text-text-primary disabled:opacity-40"
            disabled={runControlsBusy || !runId}
            onClick={() => onResumeRun?.()}
          >
            Fortsetzen
          </button>
        )}
        {(activeRunCount > 0 || canStop) && (
          <button
            type="button"
            className="rounded border border-danger/40 px-3 py-1.5 text-[10px] uppercase tracking-wider text-danger disabled:opacity-40"
            disabled={runControlsBusy}
            onClick={() => onCancelAllRunning?.()}
          >
            Alle Runs beenden
          </button>
        )}
      </div>
      <div className="mt-2 grid gap-1">
        <p>
          Run: <span className="break-all text-text-primary">{runId || '—'}</span> · Status:{' '}
          <span className="text-text-primary">{runStatus || 'idle'}</span>
        </p>
        <p>
          Queue (global): pending <span className="text-text-primary">{queueStats?.pending ?? '—'}</span> · staged{' '}
          <span className="text-text-primary">{queueStats?.staged ?? '—'}</span> · error{' '}
          <span className="text-warning">{queueStats?.error ?? '—'}</span>
        </p>
        <p>
          Run verarbeitet: <span className="text-text-primary">{liveLog?.total_inserted ?? 0}</span> /{' '}
          {Math.min(liveLog?.total_seen ?? 0, batchRunTop)} · Fehler:{' '}
          <span className="text-warning">{liveLog?.total_failed ?? 0}</span>
        </p>
        {liveLog?.last_error && <p className="text-danger">Run: {liveLog.last_error}</p>}
        {queueStats?.last_sync_error && <p className="text-warning">Sync: {queueStats.last_sync_error}</p>}
      </div>
      {runStatus === 'running' && (
        <div className="mt-2">
          <div className="h-1.5 w-full rounded bg-bg-base/60">
            <div className="h-1.5 rounded bg-accent-soft transition-all" style={{ width: `${progressPct}%` }} />
          </div>
          <p className="mt-1 text-[10px]">
            Fortschritt {progress?.cursor_index ?? 0} / {progress?.total_seen ?? '—'}
          </p>
        </div>
      )}
      {progress?.current_row && runStatus === 'running' && (
        <div className="mt-3 rounded border border-warning/40 bg-warning/10 p-2">
          <p className="uppercase tracking-wider text-warning">Klassifiziere gerade…</p>
          <p>
            {progress.current_row.counterparty_name || '—'} · {progress.current_row.booking_date || '—'} ·{' '}
            {progress.current_row.amount != null ? formatEuroDE(progress.current_row.amount) : '—'}
          </p>
          <p className="font-mono text-[10px]">{clipIban(progress.current_row.counterparty_iban)}</p>
          {progress.current_row.purpose && (
            <p className="mt-1 text-[10px] text-text-primary" title={progress.current_row.purpose}>
              {clipText(progress.current_row.purpose, 80)}
            </p>
          )}
        </div>
      )}
      {(queueErrors || []).length > 0 && (
        <div className="mt-3 rounded border border-danger/30 bg-danger/10 p-2">
          <p className="mb-1 uppercase tracking-wider text-danger">Queue-Fehler</p>
          {queueErrors.slice(0, 5).map((row) => (
            <div key={row.id} className="border-t border-danger/20 py-1">
              {row.counterparty_name || row.bb_external_id}: {row.last_error || 'Fehler'}
            </div>
          ))}
        </div>
      )}
      <div className="mt-3 rounded border border-accent-soft/40 bg-accent-soft/10 p-2">
        <p className="mb-1 uppercase tracking-wider text-text-primary">
          Live-Reader ({items.length}/{stageListLimit})
        </p>
        <div className="max-h-64 space-y-1 overflow-y-auto">
          {!runId && <p>Kein aktiver Run — „Queue verarbeiten“ starten.</p>}
          {runId && items.length === 0 && runStatus === 'running' && (
            <p>Run läuft — warte auf erste klassifizierte Zeile…</p>
          )}
          {runId && items.length === 0 && runStatus && runStatus !== 'running' && (
            <p>Run beendet — keine Stage-Zeilen in diesem Lauf.</p>
          )}
          {items.map((row) => (
            <div
              key={row.id}
              className={`rounded border px-2 py-1 ${
                row.queue_id === currentProcessingQueueId
                  ? 'border-warning/60 bg-warning/10'
                  : 'border-border-glow/30 bg-bg-base/20'
              }`}
            >
              <p>
                {row.booking_date || '—'} · {row.amount != null ? formatEuroDE(row.amount) : '—'} ·{' '}
                {row.counterparty_name || '—'} · {row.matching_status}
                {row.entity_label ? ` · ${row.entity_label}` : ''}
              </p>
              <p className="mt-0.5 text-[10px] text-text-faint" title={row.purpose || ''}>
                {clipText(row.purpose, 60)}
              </p>
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}
