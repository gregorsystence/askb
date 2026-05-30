import { useMemo, useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { finanzenApi } from '../../lib/api'

function readableError(err) {
  const detail = err?.response?.data?.detail
  if (typeof detail === 'string') return detail
  return err?.message || 'unbekannt'
}

export function BbInvoiceBatchPanel({
  mandantId = '',
  invoiceMonth = '',
  senderType = '',
  bbPresentFilter = '',
  bbPaidFilter = '',
}) {
  const [runId, setRunId] = useState(null)
  const [action, setAction] = useState('check_present')
  const [dryRun, setDryRun] = useState(true)
  const [notice, setNotice] = useState('')

  const startMutation = useMutation({
    mutationFn: () => {
      const filters = {
        mandant_id: mandantId || null,
        invoice_month: invoiceMonth || null,
        sender_type: senderType || null,
        classification_status: 'finalized',
        invoice_correct: true,
        limit: 200,
        top: 50,
      }
      if (bbPresentFilter === 'yes') filters.bb_present = true
      if (bbPresentFilter === 'no') filters.bb_present = false
      if (bbPaidFilter === 'yes') filters.bb_paid = true
      if (bbPaidFilter === 'no') filters.bb_paid = false
      return finanzenApi.bbInvoices.startRun({ action, dry_run: dryRun, filters })
    },
    onSuccess: (data) => {
      setRunId(data.run_id)
      setNotice(`Batch-Lauf gestartet: ${data.action}`)
    },
    onError: (err) => setNotice(`Fehler: ${readableError(err)}`),
  })

  const liveLogQuery = useQuery({
    queryKey: ['bb-invoice-run-live-log', runId],
    queryFn: () => finanzenApi.bbInvoices.liveLog(runId),
    enabled: Boolean(runId),
    refetchInterval: runId ? 2500 : false,
  })

  const items = liveLogQuery.data?.items || []
  const runStatus = liveLogQuery.data?.status

  const actionLabel = useMemo(() => {
    if (action === 'pull_status') return 'Status pullen'
    if (action === 'upload') return 'Upload'
    return 'Vorhanden prüfen'
  }, [action])

  return (
    <section id="batch-sync" className="askb-card p-5">
      <p className="text-xs uppercase tracking-[0.2em] text-text-muted">Batch-Sync (Rechnungen → BB)</p>
      <p className="mt-1 text-xs text-text-muted">
        Filter oben gelten für diesen Batch-Lauf. Eine Aktion pro Lauf, Live-Log pro Rechnung.
      </p>
      {notice && (
        <p className="mt-2 rounded border border-border-glow/40 bg-bg-base/30 px-3 py-2 text-xs text-text-muted">
          {notice}
        </p>
      )}
      <div className="mt-3 flex flex-wrap items-end gap-3">
        <label className="flex flex-col gap-1">
          <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Aktion</span>
          <select className="askb-input" value={action} onChange={(e) => setAction(e.target.value)}>
            <option value="check_present">Vorhanden prüfen</option>
            <option value="pull_status">Status pullen</option>
            <option value="upload">Upload</option>
          </select>
        </label>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={dryRun} onChange={(e) => setDryRun(e.target.checked)} />
          Dry-Run (Upload)
        </label>
        <button
          type="button"
          className="askb-button-primary px-4 py-2 text-xs uppercase tracking-[0.16em]"
          onClick={() => startMutation.mutate()}
          disabled={startMutation.isPending}
        >
          {actionLabel} starten
        </button>
      </div>
      <div className="mt-4 overflow-x-auto rounded border border-border-glow/40">
        <div className="border-b border-border-glow/30 px-3 py-2 text-xs uppercase tracking-[0.16em] text-text-muted">
          Live-Log · Run {runId || '—'} · Status {runStatus || '—'} · {items.length} Zeilen
        </div>
        <table className="min-w-full text-sm">
          <thead>
            <tr className="text-left text-xs uppercase tracking-[0.16em] text-text-muted">
              <th className="px-3 py-2">Rechnungsnr.</th>
              <th className="px-3 py-2">OK</th>
              <th className="px-3 py-2">Zusammenfassung</th>
            </tr>
          </thead>
          <tbody>
            {items.map((row) => (
              <tr key={row.id} className="border-t border-border-glow/40">
                <td className="px-3 py-2">{row.invoice_nr || row.invoice_id}</td>
                <td className="px-3 py-2">{row.ok ? '✓' : '✗'}</td>
                <td className="px-3 py-2">{row.summary || '—'}</td>
              </tr>
            ))}
            {!items.length && (
              <tr>
                <td colSpan={3} className="px-3 py-4 text-text-muted">
                  Keine Ergebnisse — Batch starten.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </section>
  )
}
