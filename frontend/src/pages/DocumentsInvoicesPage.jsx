import { Fragment, useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { documentsApi } from '../lib/api'

function clip(value, max = 52) {
  const text = String(value || '').trim()
  if (!text) return '—'
  if (text.length <= max) return text
  return `${text.slice(0, max)}…`
}

function money(value) {
  if (value == null || value === '') return '—'
  const num = Number(value)
  if (!Number.isFinite(num)) return String(value)
  return `${num.toFixed(2)} EUR`
}

function readableError(err) {
  return err?.response?.data?.detail || err?.message || 'unbekannt'
}

export function DocumentsInvoicesPage() {
  const qc = useQueryClient()
  const [q, setQ] = useState('')
  const [senderType, setSenderType] = useState('')
  const [status, setStatus] = useState('')
  const [senderFirstname, setSenderFirstname] = useState('')
  const [senderLastname, setSenderLastname] = useState('')
  const [expandedRowId, setExpandedRowId] = useState(null)
  const [fieldState, setFieldState] = useState({})
  const [consistencyReport, setConsistencyReport] = useState(null)
  const [consistencyError, setConsistencyError] = useState('')

  const invoicesQuery = useQuery({
    queryKey: ['documents-invoices-list', senderType, status, senderFirstname, senderLastname],
    queryFn: () =>
      documentsApi.listInvoices({
        limit: 500,
        sender_type: senderType || undefined,
        classification_status: status || undefined,
        sender_firstname: senderFirstname || undefined,
        sender_lastname: senderLastname || undefined,
      }),
  })

  const saveFieldMutation = useMutation({
    mutationFn: ({ documentId, payload }) => documentsApi.upsertInvoice(documentId, payload),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['documents-invoices-list'] })
    },
  })

  const hydrateMutation = useMutation({
    mutationFn: (documentId) => documentsApi.hydrateInvoice(documentId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['documents-invoices-list'] })
    },
  })

  const consistencyMutation = useMutation({
    mutationFn: () => documentsApi.invoiceConsistency({ sample_limit: 200, verify_hash: false }),
    onSuccess: (data) => {
      setConsistencyReport(data)
      setConsistencyError('')
    },
    onError: (err) => {
      setConsistencyError(readableError(err))
    },
  })

  const rows = useMemo(() => {
    const all = invoicesQuery.data || []
    const needle = q.trim().toLowerCase()
    return all.filter((row) => {
      if (!needle) return true
      const hay = [
        row.invoice_nr,
        row.sender_name,
        row.sender_firstname,
        row.sender_company,
        row.sender_email,
        row.recipient_company,
        row.document_file_name,
      ]
        .map((v) => String(v || '').toLowerCase())
        .join(' ')
      return hay.includes(needle)
    })
  }, [invoicesQuery.data, q])

  const effectiveExpandedRowId = expandedRowId && rows.some((row) => row.id === expandedRowId) ? expandedRowId : null

  function parseFieldValue(field, value) {
    const trimmed = String(value ?? '').trim()
    if (!trimmed) return null
    if (BOOLEAN_FIELDS.has(field)) return ['true', '1', 'yes', 'ja'].includes(trimmed.toLowerCase())
    return trimmed
  }

  const setFieldMode = (field, patch) => {
    setFieldState((prev) => ({ ...prev, [field]: { ...(prev[field] || {}), ...patch } }))
  }

  function startEdit(row, field) {
    setFieldMode(field, {
      mode: 'edit',
      draft: row[field] == null ? '' : String(row[field]),
      error: '',
    })
  }

  function cancelEdit(field) {
    setFieldMode(field, { mode: 'view', draft: '', error: '' })
  }

  async function saveField(row, field) {
    const state = fieldState[field] || {}
    const draft = state.draft ?? (row[field] == null ? '' : String(row[field]))
    setFieldMode(field, { mode: 'saving', error: '' })
    try {
      await saveFieldMutation.mutateAsync({
        documentId: row.document_id,
        payload: { [field]: parseFieldValue(field, draft) },
      })
      setFieldMode(field, { mode: 'saved', error: '' })
      window.setTimeout(() => {
        setFieldMode(field, { mode: 'view', error: '' })
      }, 1200)
    } catch (err) {
      setFieldMode(field, { mode: 'error', error: readableError(err) })
    }
  }

  function renderEditableField(row, field, label, readOnly = false) {
    const state = fieldState[field] || { mode: 'view', draft: '', error: '' }
    const active = state.mode === 'edit' || state.mode === 'error'
    const saving = state.mode === 'saving'
    const raw = row?.[field]
    const shown = raw == null || raw === '' ? '—' : String(raw)
    if (readOnly) {
      return (
        <div key={field} className="rounded border border-border-glow/40 p-2">
          <p className="text-[10px] uppercase tracking-[0.12em] text-text-muted">{label}</p>
          <p className="mt-1 text-sm text-text-primary">{shown}</p>
        </div>
      )
    }

    return (
      <div key={field} className="rounded border border-border-glow/40 p-2">
        <p className="text-[10px] uppercase tracking-[0.12em] text-text-muted">{label}</p>
        {active ? (
          <>
            <input
              className="askb-input mt-1 h-9"
              autoFocus
              value={state.draft ?? ''}
              disabled={saving}
              onChange={(event) => setFieldMode(field, { draft: event.target.value })}
              onKeyDown={(event) => {
                event.stopPropagation()
                if (event.key === 'Enter') {
                  event.preventDefault()
                  saveField(row, field)
                }
                if (event.key === 'Escape') {
                  event.preventDefault()
                  cancelEdit(field)
                }
              }}
            />
            {state.error && <p className="mt-1 text-[11px] text-danger">{state.error}</p>}
          </>
        ) : (
          <button
            type="button"
            className="mt-1 w-full text-left text-sm text-text-primary hover:text-accent"
            onClick={() => startEdit(row, field)}
          >
            {shown}
          </button>
        )}
        <p className="mt-1 text-[10px] uppercase tracking-[0.12em] text-text-faint">
          {saving ? 'saving' : state.mode === 'saved' ? 'saved' : state.mode === 'error' ? 'error' : 'view'}
        </p>
      </div>
    )
  }

  return (
    <div className="flex flex-col gap-6">
      <header>
        <p className="text-xs uppercase tracking-[0.32em] text-text-muted">Dokumente</p>
        <h1 className="mt-2 font-display text-3xl tracking-[0.16em] uppercase">Rechnungen</h1>
        <p className="mt-2 text-sm text-text-muted">
          Übersicht der Rechnungs-Metadaten aus dem dedizierten Invoice-Domainmodell.
        </p>
      </header>

      <section className="askb-card p-5">
        <div className="grid gap-3 md:grid-cols-5">
          <label className="flex flex-col gap-1 md:col-span-2">
            <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Suche</span>
            <input
              className="askb-input"
              value={q}
              onChange={(event) => setQ(event.target.value)}
              placeholder="Rechnungsnr, Absender, E-Mail …"
            />
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Absendertyp</span>
            <select className="askb-input" value={senderType} onChange={(event) => setSenderType(event.target.value)}>
              <option value="">Alle</option>
              <option value="subunternehmer">Subunternehmer</option>
              <option value="lieferant">Lieferant</option>
              <option value="kunde">Kunde</option>
              <option value="mandant">Mandant</option>
            </select>
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Status</span>
            <select className="askb-input" value={status} onChange={(event) => setStatus(event.target.value)}>
              <option value="">Alle</option>
              <option value="not_finalized">not_finalized</option>
              <option value="finalized">finalized</option>
            </select>
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Subunternehmer Vorname</span>
            <input className="askb-input" value={senderFirstname} onChange={(event) => setSenderFirstname(event.target.value)} />
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Subunternehmer Nachname</span>
            <input className="askb-input" value={senderLastname} onChange={(event) => setSenderLastname(event.target.value)} />
          </label>
        </div>

        <div className="mt-3 text-xs text-text-muted">
          Treffer: <span className="text-text-primary">{rows.length}</span> / Gesamt:{' '}
          <span className="text-text-primary">{(invoicesQuery.data || []).length}</span>
        </div>
        <div className="mt-3 flex flex-wrap gap-2">
          <button
            type="button"
            className="rounded border border-border-glow/60 px-3 py-2 text-xs uppercase tracking-[0.14em] text-text-muted hover:text-text-primary"
            onClick={() => consistencyMutation.mutate()}
            disabled={consistencyMutation.isPending}
          >
            {consistencyMutation.isPending ? 'Prüfe…' : 'DB/FS prüfen'}
          </button>
          <button
            type="button"
            className="rounded border border-warning/60 px-3 py-2 text-xs uppercase tracking-[0.14em] text-warning"
            onClick={() => {
              const row = rows.find((x) => x.id === effectiveExpandedRowId) || rows[0]
              if (row) hydrateMutation.mutate(row.document_id)
            }}
            disabled={!rows.length || hydrateMutation.isPending}
          >
            {hydrateMutation.isPending ? 'Nachziehen…' : 'Fehlende Felder nachziehen'}
          </button>
        </div>
        {!!consistencyError && <p className="mt-2 text-xs text-danger">Prüfung fehlgeschlagen: {consistencyError}</p>}
        {consistencyReport?.summary && (
          <p className="mt-2 text-xs text-text-muted">
            Prüfreport: OK {consistencyReport.summary?.status_counts?.ok || 0}, missing_file{' '}
            {consistencyReport.summary?.status_counts?.missing_file || 0}, hash_mismatch{' '}
            {consistencyReport.summary?.status_counts?.hash_mismatch || 0}, orphan_files {consistencyReport.summary?.orphan_file_count || 0}
          </p>
        )}
      </section>

      <section className="askb-card p-4">
        <p className="text-xs uppercase tracking-[0.2em] text-text-muted">Rechnungsliste (Quelle: documents_invoices)</p>
        {invoicesQuery.isLoading && <p className="mt-3 text-sm text-text-muted">Lade Rechnungen…</p>}
        {invoicesQuery.isError && <p className="mt-3 text-sm text-danger">Fehler beim Laden: {readableError(invoicesQuery.error)}</p>}
        {!invoicesQuery.isLoading && !invoicesQuery.isError && (
          <div className="mt-3 overflow-x-auto rounded border border-border-glow/40">
            <table className="w-full min-w-[1100px] text-xs">
              <thead className="bg-bg-elevated/95 text-left text-text-muted">
                <tr>
                  <th className="px-2 py-2">Rechnungsnr</th>
                  <th className="px-2 py-2">Datum</th>
                  <th className="px-2 py-2">Datei</th>
                  <th className="px-2 py-2">Absender</th>
                  <th className="px-2 py-2">Betrag</th>
                  <th className="px-2 py-2">Status</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => {
                  const isExpanded = effectiveExpandedRowId === row.id
                  return (
                    <Fragment key={row.id}>
                      <tr
                        className={`cursor-pointer border-t border-border-glow/30 ${isExpanded ? 'bg-accent/10' : 'hover:bg-bg-base/30'}`}
                        onClick={() => {
                          setFieldState({})
                          setExpandedRowId((prev) => (prev === row.id ? null : row.id))
                        }}
                      >
                        <td className="px-2 py-2 text-text-primary">{clip(row.invoice_nr, 24)}</td>
                        <td className="px-2 py-2 text-text-muted">{row.invoice_date || '—'}</td>
                        <td className="px-2 py-2 text-text-muted">{clip(row.document_stored_name || row.document_file_name, 32)}</td>
                        <td className="px-2 py-2 text-text-primary">{clip(row.sender_company || row.sender_name, 30)}</td>
                        <td className="px-2 py-2 text-text-primary">{money(row.value_euro || row.value_gross_euro)}</td>
                        <td className="px-2 py-2 text-text-muted">{row.classification_status || '—'}</td>
                      </tr>
                      {isExpanded && (
                        <tr className="border-t border-border-glow/30 bg-bg-base/20">
                          <td colSpan={6} className="px-3 py-3">
                            <div className="grid gap-3 xl:grid-cols-[52%_48%]">
                              <div className="rounded border border-border-glow/40 bg-bg-base/30 p-3">
                                <p className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Dokumentenviewer</p>
                                <p className="mt-1 text-xs text-text-muted">{row.document_stored_name || row.document_file_name || 'Dokument'}</p>
                                <div className="mt-2 overflow-hidden rounded border border-border-glow/30">
                                  <iframe
                                    title={`preview-${row.document_id}`}
                                    src={documentsApi.fileUrl(row.document_id)}
                                    className="h-[460px] w-full bg-white"
                                  />
                                </div>
                              </div>
                              <div className="rounded border border-border-glow/40 bg-bg-base/30 p-3">
                                <p className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Rechnungswerte</p>
                                <div className="mt-2 grid gap-2 md:grid-cols-2">
                                  {EDITABLE_FIELDS.map((field) =>
                                    renderEditableField(row, field.key, field.label, Boolean(field.readOnly)),
                                  )}
                                </div>
                                {!!saveFieldMutation.error && (
                                  <p className="mt-2 text-xs text-danger">
                                    Speichern fehlgeschlagen: {readableError(saveFieldMutation.error)}
                                  </p>
                                )}
                              </div>
                            </div>
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  )
}

const BOOLEAN_FIELDS = new Set(['tax_exchange'])

const EDITABLE_FIELDS = [
  { key: 'invoice_nr', label: 'Rechnungsnummer' },
  { key: 'invoice_date', label: 'Rechnungsdatum' },
  { key: 'document_file_name', label: 'Dokumentdateiname', readOnly: true },
  { key: 'sender_type', label: 'Absendertyp' },
  { key: 'sender_firstname', label: 'Subunternehmer Vorname' },
  { key: 'sender_name', label: 'Subunternehmer Nachname' },
  { key: 'sender_company', label: 'Absender Firma' },
  { key: 'sender_email', label: 'Absender E-Mail' },
  { key: 'recipient_company', label: 'Empfänger Firma' },
  { key: 'value_euro', label: 'Betrag EUR' },
  { key: 'value_net_euro', label: 'Netto EUR' },
  { key: 'value_vat_euro', label: 'USt EUR' },
  { key: 'value_vat_percent', label: 'USt %' },
  { key: 'value_gross_euro', label: 'Brutto EUR' },
  { key: 'tax_exchange', label: 'Tax Exchange (true/false)' },
  { key: 'notes', label: 'Notizen' },
]

