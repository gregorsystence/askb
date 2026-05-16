import { useMemo, useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { Card } from '../components/ui/Card'
import { importApi } from '../lib/api'

function readError(err) {
  return err?.response?.data?.detail || err?.message || 'Unbekannter Fehler'
}

export function SharepointMigrationPage() {
  const [limit, setLimit] = useState(200)
  const [selected, setSelected] = useState(new Set())
  const [notice, setNotice] = useState('')
  const [errorMsg, setErrorMsg] = useState('')
  const [applyResult, setApplyResult] = useState(null)

  const previewQuery = useQuery({
    queryKey: ['sharepoint-migration-preview', limit],
    queryFn: () => importApi.migrationPreview({ limit }),
  })

  const items = previewQuery.data?.items || []
  const eligibleIds = useMemo(
    () =>
      items
        .filter((x) => x.can_apply && x.target_name !== (x.sharepoint_filename || x.db_filename || ''))
        .map((x) => x.document_id),
    [items],
  )

  const applyMutation = useMutation({
    mutationFn: ({ document_ids }) =>
      importApi.migrationApply({
        limit,
        document_ids,
      }),
    onSuccess: (data) => {
      setApplyResult(data)
      setErrorMsg('')
      setNotice(`Sync abgeschlossen: ${data.applied} angewendet, ${data.failed} fehlgeschlagen.`)
      setSelected(new Set())
      previewQuery.refetch()
    },
    onError: (err) => {
      setNotice('')
      setErrorMsg(readError(err))
    },
  })

  const toggleSelect = (id) => {
    setSelected((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  const selectAllEligible = () => {
    setSelected(new Set(eligibleIds))
  }

  const clearSelection = () => setSelected(new Set())

  return (
    <div className="flex flex-col gap-6">
      <header>
        <p className="text-xs uppercase tracking-[0.32em] text-text-muted">Import / Inbox</p>
        <h1 className="mt-2 font-display text-3xl tracking-[0.16em] uppercase">
          SharePoint Dateinamen-Sync
        </h1>
        <p className="mt-2 text-sm text-text-muted">
          Korrigiert bestehende Dateinamens-Abweichungen zwischen Datenbank und SharePoint auf den
          neuen kanonischen deutschen Dateinamen.
        </p>
      </header>

      <Card title="Aktionen" subtitle="Dry-Run Vorschau und gezieltes Anwenden">
        <div className="grid gap-3 md:grid-cols-[140px_1fr_auto_auto_auto]">
          <input
            className="askb-input"
            type="number"
            min={1}
            max={1000}
            value={limit}
            onChange={(e) => setLimit(Math.max(1, Math.min(1000, Number(e.target.value) || 1)))}
          />
          <div className="rounded border border-border-glow/40 bg-bg-base/20 px-3 py-2 text-xs text-text-muted">
            Kandidaten: {items.length} | Auswaehlbar: {eligibleIds.length} | Markiert: {selected.size}
          </div>
          <button
            type="button"
            className="rounded border border-border-glow/60 px-3 py-2 text-xs uppercase tracking-[0.18em] text-text-muted hover:border-accent-soft/60 hover:text-text-primary"
            onClick={() => previewQuery.refetch()}
          >
            Vorschau neu laden
          </button>
          <button
            type="button"
            className="rounded border border-border-glow/60 px-3 py-2 text-xs uppercase tracking-[0.18em] text-text-muted hover:border-accent-soft/60 hover:text-text-primary"
            onClick={selectAllEligible}
          >
            Alle markierbaren waehlen
          </button>
          <button
            type="button"
            className="rounded border border-border-glow/60 px-3 py-2 text-xs uppercase tracking-[0.18em] text-text-muted hover:border-accent-soft/60 hover:text-text-primary"
            onClick={clearSelection}
          >
            Auswahl loeschen
          </button>
        </div>
        <div className="mt-3 flex flex-wrap gap-2">
          <button
            type="button"
            className={`rounded px-4 py-2 text-xs uppercase tracking-[0.18em] ${selected.size > 0 && !applyMutation.isPending ? 'bg-accent-soft text-text-primary hover:bg-accent-soft/80' : 'bg-bg-elev text-text-faint cursor-not-allowed'}`}
            disabled={selected.size === 0 || applyMutation.isPending}
            onClick={() => applyMutation.mutate({ document_ids: Array.from(selected) })}
          >
            {applyMutation.isPending ? 'Wird angewendet…' : 'Auswahl anwenden'}
          </button>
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
        {errorMsg && (
          <p className="mt-3 rounded border border-danger/30 bg-danger/10 px-3 py-2 text-xs text-danger">
            {errorMsg}
          </p>
        )}
      </Card>

      <section className="askb-card p-0">
        <div className="overflow-x-auto">
          <table className="min-w-[1300px] w-full border-collapse text-sm">
            <thead className="bg-bg-elev/60 text-text-muted">
              <tr className="border-b border-border-glow text-[10px] uppercase tracking-[0.2em]">
                <th className="px-3 py-2 text-left">Markieren</th>
                <th className="px-3 py-2 text-left">Contractor</th>
                <th className="px-3 py-2 text-left">Dokument-ID</th>
                <th className="px-3 py-2 text-left">DB-Dateiname</th>
                <th className="px-3 py-2 text-left">SharePoint-Dateiname</th>
                <th className="px-3 py-2 text-left">Zielname (kanonisch)</th>
                <th className="px-3 py-2 text-left">Status</th>
              </tr>
            </thead>
            <tbody>
              {items.map((row) => {
                const needsSync =
                  row.target_name !== (row.sharepoint_filename || row.db_filename || '')
                const canSelect = row.can_apply && needsSync
                return (
                  <tr key={row.document_id} className="border-b border-border-glow/50 align-top">
                    <td className="px-3 py-2">
                      <input
                        type="checkbox"
                        checked={selected.has(row.document_id)}
                        onChange={() => toggleSelect(row.document_id)}
                        disabled={!canSelect}
                      />
                    </td>
                    <td className="px-3 py-2 text-xs text-text-primary">{row.contractor_name || '—'}</td>
                    <td className="px-3 py-2 text-xs text-text-faint">{row.document_id}</td>
                    <td className="px-3 py-2 text-xs text-text-muted">{row.db_filename || '—'}</td>
                    <td className="px-3 py-2 text-xs text-text-muted">
                      {row.sharepoint_filename || '—'}
                    </td>
                    <td className="px-3 py-2 text-xs text-text-primary">{row.target_name || '—'}</td>
                    <td className="px-3 py-2 text-xs">
                      {!row.can_apply ? (
                        <span className="text-danger">{row.issue || 'nicht anwendbar'}</span>
                      ) : needsSync ? (
                        <span className="text-warning">Sync noetig</span>
                      ) : (
                        <span className="text-success">Bereits synchron</span>
                      )}
                    </td>
                  </tr>
                )
              })}
              {!items.length && (
                <tr>
                  <td className="px-3 py-3 text-xs text-text-muted" colSpan={7}>
                    Keine Kandidaten gefunden.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </section>

      {applyResult?.results?.length > 0 && (
        <Card title="Letzte Apply-Ergebnisse">
          <div className="max-h-72 overflow-auto space-y-1 text-xs">
            {applyResult.results.map((r) => (
              <p key={`${r.document_id}-${r.status}`}>
                <span
                  className={
                    r.status === 'applied'
                      ? 'text-success'
                      : r.status === 'failed'
                        ? 'text-danger'
                        : 'text-text-muted'
                  }
                >
                  [{r.status}]
                </span>{' '}
                {r.document_id} - {r.message}
              </p>
            ))}
          </div>
        </Card>
      )}
    </div>
  )
}
