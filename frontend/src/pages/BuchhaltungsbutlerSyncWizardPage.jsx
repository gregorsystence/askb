import { Fragment, useEffect, useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { buchhaltungsbutlerSyncApi, invoicesApi, mandantsApi } from '../lib/api'
import { formatEuroDE } from '../lib/currencyFormat'
import { ensurePdfBlob } from '../lib/blobUtils'

const SENDER_TYPE_LABELS = {
  subunternehmer: 'Subunternehmer',
  lieferant: 'Lieferant',
  mandant: 'Mandant',
  kunde: 'Kunde',
}

function clip(value, max = 48) {
  const text = String(value || '').trim()
  if (!text) return '—'
  if (text.length <= max) return text
  return `${text.slice(0, max)}…`
}

function readableError(err) {
  const detail = err?.response?.data?.detail
  if (typeof detail === 'string') return detail
  if (detail && typeof detail === 'object') return JSON.stringify(detail)
  return err?.message || 'unbekannt'
}

function boolBadge(value, { yes = 'ja', no = 'nein', conflict = null } = {}) {
  if (conflict) {
    return <span className="rounded border border-amber-400/50 px-2 py-0.5 text-[10px] uppercase tracking-wider text-amber-200">{conflict}</span>
  }
  if (value === true) {
    return <span className="rounded border border-emerald-400/40 px-2 py-0.5 text-[10px] uppercase tracking-wider text-emerald-200">{yes}</span>
  }
  if (value === false) {
    return <span className="rounded border border-border-glow/60 px-2 py-0.5 text-[10px] uppercase tracking-wider text-text-muted">{no}</span>
  }
  return <span className="text-text-muted">—</span>
}

function InvoiceRowViewer({ invoiceId }) {
  const [blobUrl, setBlobUrl] = useState('')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError('')
    invoicesApi
      .invoiceFileBlob(invoiceId)
      .then(({ blob, contentType }) => {
        if (cancelled) return
        const nextUrl = URL.createObjectURL(ensurePdfBlob(blob, { contentType }))
        setBlobUrl((prev) => {
          if (prev) URL.revokeObjectURL(prev)
          return nextUrl
        })
        setLoading(false)
      })
      .catch((err) => {
        if (cancelled) return
        setError(readableError(err))
        setLoading(false)
      })
    return () => {
      cancelled = true
      setBlobUrl((prev) => {
        if (prev) URL.revokeObjectURL(prev)
        return ''
      })
    }
  }, [invoiceId])

  if (loading) return <p className="p-4 text-sm text-text-muted">PDF wird geladen…</p>
  if (error) return <p className="p-4 text-sm text-danger">{error}</p>
  return <iframe title="Rechnung" src={blobUrl} className="h-[520px] w-full bg-white" />
}

function ResponseLog({ envelope }) {
  const [showRequest, setShowRequest] = useState(false)
  const [showResponse, setShowResponse] = useState(true)
  if (!envelope) {
    return <p className="text-xs text-text-muted">Noch keine Aktion ausgeführt.</p>
  }
  return (
    <div className="space-y-2 text-xs">
      <p className={envelope.ok ? 'text-emerald-200' : 'text-danger'}>
        {envelope.derived?.summary_de || envelope.error?.message || (envelope.ok ? 'OK' : 'Fehler')}
      </p>
      {envelope.error?.code != null && (
        <p className="text-danger">BB error_code: {String(envelope.error.code)}</p>
      )}
      {!!envelope.persisted_fields?.length && (
        <p className="text-text-muted">Persistiert: {envelope.persisted_fields.join(', ')}</p>
      )}
      <button
        type="button"
        className="text-text-primary underline"
        onClick={() => setShowRequest((v) => !v)}
      >
        {showRequest ? 'Request ausblenden' : 'Request anzeigen'}
      </button>
      {showRequest && (
        <pre className="max-h-40 overflow-auto rounded border border-border-glow/40 bg-bg-base/50 p-2 text-[10px]">
          {JSON.stringify(envelope.request, null, 2)}
        </pre>
      )}
      <button
        type="button"
        className="text-text-primary underline"
        onClick={() => setShowResponse((v) => !v)}
      >
        {showResponse ? 'Response ausblenden' : 'Response anzeigen'}
      </button>
      {showResponse && (
        <pre className="max-h-56 overflow-auto rounded border border-border-glow/40 bg-bg-base/50 p-2 text-[10px]">
          {JSON.stringify(envelope.response ?? envelope.error ?? envelope, null, 2)}
        </pre>
      )}
    </div>
  )
}

function BbSyncPanel({ row }) {
  const queryClient = useQueryClient()
  const [accountDraft, setAccountDraft] = useState(row.bb_posting_account || '')
  const [lastEnvelope, setLastEnvelope] = useState(row.bb_last_response || null)
  const [pendingAction, setPendingAction] = useState('')

  useEffect(() => {
    setAccountDraft(row.bb_posting_account || '')
    setLastEnvelope(row.bb_last_response || null)
  }, [row.id, row.bb_posting_account, row.bb_last_response])

  const invalidate = async () => {
    await queryClient.invalidateQueries({ queryKey: ['bb-sync-invoices'] })
    await queryClient.invalidateQueries({ queryKey: ['bb-sync-preflight'] })
  }

  const onSuccess = async (data) => {
    setLastEnvelope(data)
    await invalidate()
  }

  const onError = (actionName, err) => {
    setLastEnvelope({
      ok: false,
      action: actionName,
      error: { message: readableError(err) },
    })
  }

  const saveConfigMutation = useMutation({
    mutationFn: () => buchhaltungsbutlerSyncApi.updateBbConfig(row.id, { bb_posting_account: accountDraft || null }),
    onMutate: () => setPendingAction('bb_config'),
    onSuccess,
    onError: (err) => onError('bb_config', err),
    onSettled: () => setPendingAction(''),
  })
  const checkPresentMutation = useMutation({
    mutationFn: () => buchhaltungsbutlerSyncApi.checkPresent(row.id),
    onMutate: () => setPendingAction('check_present'),
    onSuccess,
    onError: (err) => onError('check_present', err),
    onSettled: () => setPendingAction(''),
  })
  const pullStatusMutation = useMutation({
    mutationFn: () => buchhaltungsbutlerSyncApi.pullStatus(row.id),
    onMutate: () => setPendingAction('pull_status'),
    onSuccess,
    onError: (err) => onError('pull_status', err),
    onSettled: () => setPendingAction(''),
  })
  const validateAccountMutation = useMutation({
    mutationFn: () => buchhaltungsbutlerSyncApi.validateAccount(row.id),
    onMutate: () => setPendingAction('validate_account'),
    onSuccess,
    onError: (err) => onError('validate_account', err),
    onSettled: () => setPendingAction(''),
  })
  const uploadDryMutation = useMutation({
    mutationFn: () => buchhaltungsbutlerSyncApi.upload(row.id, { dry_run: true }),
    onMutate: () => setPendingAction('upload_dry'),
    onSuccess,
    onError: (err) => onError('upload', err),
    onSettled: () => setPendingAction(''),
  })
  const uploadLiveMutation = useMutation({
    mutationFn: () => buchhaltungsbutlerSyncApi.upload(row.id, { dry_run: false }),
    onMutate: () => setPendingAction('upload_live'),
    onSuccess,
    onError: (err) => onError('upload', err),
    onSettled: () => setPendingAction(''),
  })

  const isPending = Boolean(pendingAction)

  const handleLiveUpload = () => {
    if (!window.confirm('Rechnung wirklich live nach BuchhaltungsButler hochladen?')) return
    uploadLiveMutation.mutate()
  }

  return (
    <div className="space-y-3">
      <p className="text-[10px] uppercase tracking-[0.16em] text-text-muted">BuchhaltungsButler Sync</p>

      <div className="flex flex-wrap gap-2">
        {boolBadge(row.bb_present, { yes: 'In BB', no: 'Nicht in BB', conflict: row.bb_match_confidence === 'conflict' ? 'Konflikt' : null })}
        {boolBadge(row.bb_posting_account_set, { yes: 'Konto gesetzt', no: 'Konto offen' })}
        {boolBadge(row.bb_paid, { yes: 'BB bezahlt', no: 'BB offen' })}
      </div>
      <p className="text-[10px] text-text-muted">
        Hinweis: Zahlung kann out-of-system erfolgen — BB-Status kann „offen“ bleiben.
      </p>

      <label className="flex flex-col gap-1">
        <span className="text-[10px] uppercase tracking-[0.14em] text-text-muted">Buchungskonto (ASKB)</span>
        <div className="flex gap-2">
          <input
            className="askb-input flex-1"
            value={accountDraft}
            onChange={(e) => setAccountDraft(e.target.value)}
            placeholder="z.B. 1371"
          />
          <button
            type="button"
            className="rounded border border-border-glow/60 px-2 py-1 text-[10px] uppercase tracking-wider"
            disabled={isPending || saveConfigMutation.isPending}
            onClick={() => saveConfigMutation.mutate()}
          >
            Speichern
          </button>
        </div>
      </label>

      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          className="rounded border border-accent-soft/60 px-2 py-1 text-[10px] uppercase tracking-wider"
          disabled={isPending}
          onClick={() => checkPresentMutation.mutate()}
        >
          1. Vorhanden prüfen
        </button>
        <button
          type="button"
          className="rounded border border-accent-soft/60 px-2 py-1 text-[10px] uppercase tracking-wider"
          disabled={isPending}
          onClick={() => pullStatusMutation.mutate()}
        >
          2. Status pullen
        </button>
        <button
          type="button"
          className="rounded border border-accent-soft/60 px-2 py-1 text-[10px] uppercase tracking-wider"
          disabled={isPending}
          onClick={() => validateAccountMutation.mutate()}
        >
          3. Konto validieren
        </button>
        <button
          type="button"
          className="rounded border border-border-glow/60 px-2 py-1 text-[10px] uppercase tracking-wider"
          disabled={isPending}
          onClick={() => uploadDryMutation.mutate()}
        >
          4. Upload Dry-Run
        </button>
        <button
          type="button"
          className="rounded border border-amber-400/50 px-2 py-1 text-[10px] uppercase tracking-wider text-amber-100"
          disabled={isPending}
          onClick={handleLiveUpload}
        >
          5. Upload Live
        </button>
      </div>

      {isPending && <p className="text-xs text-text-muted">Aktion läuft: {pendingAction}…</p>}

      <div className="rounded border border-border-glow/40 bg-bg-base/30 p-3">
        <p className="mb-2 text-[10px] uppercase tracking-[0.14em] text-text-muted">Response-Log</p>
        <ResponseLog envelope={lastEnvelope} />
      </div>
    </div>
  )
}

export function BuchhaltungsbutlerSyncWizardPage() {
  const [expandedRowId, setExpandedRowId] = useState(null)
  const [mandantId, setMandantId] = useState('')
  const [invoiceMonth, setInvoiceMonth] = useState('')
  const [senderType, setSenderType] = useState('')
  const [bbPresentFilter, setBbPresentFilter] = useState('')
  const [bbPaidFilter, setBbPaidFilter] = useState('')

  const mandantsQuery = useQuery({
    queryKey: ['mandants'],
    queryFn: () => mandantsApi.list(),
  })

  const preflightQuery = useQuery({
    queryKey: ['bb-sync-preflight'],
    queryFn: () => buchhaltungsbutlerSyncApi.preflight(),
  })

  const queryParams = useMemo(() => {
    const params = { classification_status: 'finalized', limit: 200, invoice_correct: true }
    if (mandantId) params.mandant_id = mandantId
    if (invoiceMonth) params.invoice_month = invoiceMonth
    if (senderType) params.sender_type = senderType
    if (bbPresentFilter === 'yes') params.bb_present = true
    if (bbPresentFilter === 'no') params.bb_present = false
    if (bbPaidFilter === 'yes') params.bb_paid = true
    if (bbPaidFilter === 'no') params.bb_paid = false
    return params
  }, [mandantId, invoiceMonth, senderType, bbPresentFilter, bbPaidFilter])

  const invoicesQuery = useQuery({
    queryKey: ['bb-sync-invoices', queryParams],
    queryFn: () => buchhaltungsbutlerSyncApi.listInvoices(queryParams),
  })

  const rows = invoicesQuery.data?.items || []
  const effectiveExpandedRowId =
    expandedRowId && rows.some((row) => row.id === expandedRowId) ? expandedRowId : null

  const monthOptions = useMemo(() => {
    const options = [{ value: '', label: 'Alle Monate' }]
    const now = new Date()
    for (let i = 0; i < 24; i += 1) {
      const d = new Date(now.getFullYear(), now.getMonth() - i, 1)
      const value = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`
      const label = d.toLocaleDateString('de-DE', { month: 'long', year: '2-digit' })
      options.push({ value, label: label.charAt(0).toUpperCase() + label.slice(1) })
    }
    return options
  }, [])

  const preflight = preflightQuery.data

  return (
    <div className="flex flex-col gap-6">
      <header>
        <p className="text-xs uppercase tracking-[0.32em] text-text-muted">
          <Link to="/dokumente/rechnungen" className="hover:text-text-primary">
            Dokumente / Rechnungen
          </Link>
          {' / BB-Sync'}
        </p>
        <h1 className="mt-2 font-display text-3xl tracking-[0.16em] uppercase">
          BuchhaltungsButler-Synchronisation
        </h1>
        <p className="mt-2 text-sm text-text-muted">
          Einzeltest pro Rechnung — ein Button, ein API-Call, ein Response-Log. Kein Batch in v1.
        </p>
      </header>

      <section className="askb-card p-5">
        <p className="text-xs uppercase tracking-[0.2em] text-text-muted">Preflight</p>
        {preflightQuery.isLoading && <p className="mt-2 text-sm text-text-muted">Prüfe BB…</p>}
        {preflight && (
          <div className="mt-2 grid gap-2 text-sm md:grid-cols-4">
            <p>
              Konfiguriert:{' '}
              <span className="text-text-primary">{preflight.configured ? 'ja' : 'nein'}</span>
            </p>
            <p>
              Erreichbar:{' '}
              <span className="text-text-primary">{preflight.reachable ? 'ja' : 'nein'}</span>
            </p>
            <p>
              BB-Konten: <span className="text-text-primary">{preflight.accounts_count ?? 0}</span>
            </p>
            <p>
              Finalized:{' '}
              <span className="text-text-primary">{preflight.finalized_invoice_count ?? 0}</span>
            </p>
          </div>
        )}
        {preflight?.error && <p className="mt-2 text-xs text-danger">{preflight.error}</p>}
      </section>

      <section className="askb-card p-5">
        <div className="grid gap-3 md:grid-cols-6">
          <label className="flex flex-col gap-1 md:col-span-2">
            <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Mandant</span>
            <select className="askb-input" value={mandantId} onChange={(e) => setMandantId(e.target.value)}>
              <option value="">Alle Mandanten</option>
              {(mandantsQuery.data || []).map((m) => (
                <option key={m.id} value={m.id}>
                  {m.company_name}
                </option>
              ))}
            </select>
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Monat</span>
            <select className="askb-input" value={invoiceMonth} onChange={(e) => setInvoiceMonth(e.target.value)}>
              {monthOptions.map((opt) => (
                <option key={opt.value || 'all'} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Typ</span>
            <select className="askb-input" value={senderType} onChange={(e) => setSenderType(e.target.value)}>
              <option value="">Alle</option>
              <option value="subunternehmer">Subunternehmer</option>
              <option value="lieferant">Lieferant</option>
            </select>
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">In BB</span>
            <select className="askb-input" value={bbPresentFilter} onChange={(e) => setBbPresentFilter(e.target.value)}>
              <option value="">Alle</option>
              <option value="yes">Ja</option>
              <option value="no">Nein</option>
            </select>
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Bezahlt (BB)</span>
            <select className="askb-input" value={bbPaidFilter} onChange={(e) => setBbPaidFilter(e.target.value)}>
              <option value="">Alle</option>
              <option value="yes">Ja</option>
              <option value="no">Nein</option>
            </select>
          </label>
        </div>
        <div className="mt-3 flex flex-wrap gap-3 text-xs text-text-muted">
          <Link to="/inbox" className="underline hover:text-text-primary">
            Import Dashboard
          </Link>
          <Link to="/dokumente/rechnungen" className="underline hover:text-text-primary">
            Rechnungsliste
          </Link>
        </div>
      </section>

      <section className="askb-card p-4">
        <p className="text-xs uppercase tracking-[0.2em] text-text-muted">Rechnungsliste (Einzeltest)</p>
        {invoicesQuery.isLoading && <p className="mt-3 text-sm text-text-muted">Lade Rechnungen…</p>}
        {invoicesQuery.isError && (
          <p className="mt-3 text-sm text-danger">Fehler: {readableError(invoicesQuery.error)}</p>
        )}
        {!invoicesQuery.isLoading && !invoicesQuery.isError && (
          <div className="mt-3 overflow-x-auto rounded border border-border-glow/40">
            <table className="w-full min-w-[1100px] text-xs">
              <thead className="bg-bg-elevated/95 text-left text-text-muted">
                <tr>
                  <th className="px-2 py-2">Rechnungsnr</th>
                  <th className="px-2 py-2">Datum</th>
                  <th className="px-2 py-2">Absender</th>
                  <th className="px-2 py-2">Brutto</th>
                  <th className="px-2 py-2">In BB</th>
                  <th className="px-2 py-2">Konto</th>
                  <th className="px-2 py-2">Bezahlt</th>
                  <th className="px-2 py-2">Letzte Aktion</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => {
                  const isExpanded = effectiveExpandedRowId === row.id
                  return (
                    <Fragment key={row.id}>
                      <tr
                        className={`cursor-pointer border-t border-border-glow/30 ${isExpanded ? 'bg-accent/10' : 'hover:bg-bg-base/30'}`}
                        onClick={() => setExpandedRowId((prev) => (prev === row.id ? null : row.id))}
                      >
                        <td className="px-2 py-2">
                          {row.sample_prior_year ? (
                            <span className="mr-2 rounded border border-accent/40 px-1.5 py-0.5 text-[10px] uppercase tracking-wider text-accent">
                              Test Vorjahr
                            </span>
                          ) : null}
                          {clip(row.invoice_nr, 24)}
                        </td>
                        <td className="px-2 py-2">{row.invoice_date || '—'}</td>
                        <td className="px-2 py-2">{clip(row.sender_company || row.sender_name)}</td>
                        <td className="px-2 py-2">{formatEuroDE(row.display_amount)}</td>
                        <td className="px-2 py-2">
                          {boolBadge(row.bb_present, {
                            conflict: row.bb_match_confidence === 'conflict' ? 'Konflikt' : null,
                          })}
                        </td>
                        <td className="px-2 py-2">
                          {row.bb_posting_account_set
                            ? row.bb_posting_account_remote || row.bb_posting_account || 'ja'
                            : 'nein'}
                        </td>
                        <td className="px-2 py-2">{boolBadge(row.bb_paid)}</td>
                        <td className="px-2 py-2">{row.bb_last_action || '—'}</td>
                      </tr>
                      {isExpanded && (
                        <tr className="border-t border-border-glow/30 bg-bg-base/20">
                          <td colSpan={8} className="px-3 py-3">
                            <div className="grid gap-3 xl:grid-cols-[34%_30%_36%]">
                              <div className="rounded border border-border-glow/40 bg-bg-base/30 p-3">
                                <p className="text-[10px] uppercase tracking-[0.16em] text-text-muted">PDF</p>
                                <div className="mt-2 overflow-hidden rounded border border-border-glow/30">
                                  <InvoiceRowViewer invoiceId={row.id} />
                                </div>
                              </div>
                              <div className="rounded border border-border-glow/40 bg-bg-base/30 p-3">
                                <p className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Rechnungsdaten</p>
                                <dl className="mt-2 space-y-1 text-xs">
                                  <div className="flex justify-between gap-2">
                                    <dt className="text-text-muted">Typ</dt>
                                    <dd>{SENDER_TYPE_LABELS[row.sender_type] || row.sender_type || '—'}</dd>
                                  </div>
                                  <div className="flex justify-between gap-2">
                                    <dt className="text-text-muted">BB-ID</dt>
                                    <dd>{row.bb_external_id || '—'}</dd>
                                  </div>
                                  <div className="flex justify-between gap-2">
                                    <dt className="text-text-muted">Match</dt>
                                    <dd>{row.bb_match_confidence || '—'}</dd>
                                  </div>
                                  <div className="flex justify-between gap-2">
                                    <dt className="text-text-muted">Datei</dt>
                                    <dd>{clip(row.original_filename, 28)}</dd>
                                  </div>
                                </dl>
                              </div>
                              <div className="rounded border border-border-glow/40 bg-bg-base/30 p-3">
                                <BbSyncPanel row={row} />
                              </div>
                            </div>
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  )
                })}
                {!rows.length && (
                  <tr>
                    <td colSpan={8} className="px-3 py-6 text-center text-text-muted">
                      Keine finalized Rechnungen gefunden.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  )
}
