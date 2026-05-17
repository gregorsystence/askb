import { Fragment, useEffect, useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { contractorsApi, documentsApi } from '../lib/api'

function formatDate(value) {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleDateString('de-DE')
}

function expiryStatus(validUntil) {
  if (!validUntil) return 'ok'
  const expiry = new Date(validUntil)
  if (Number.isNaN(expiry.getTime())) return 'ok'
  const diff = Math.floor((expiry.getTime() - Date.now()) / 86400000)
  if (diff < 0) return 'expired'
  if (diff <= 30) return 'soon'
  return 'ok'
}

function certColor(status) {
  if (status === 'expired') return 'border-danger/50 bg-danger/10 text-danger'
  if (status === 'soon') return 'border-warning/50 bg-warning/15 text-warning'
  if (status === 'ok') return 'border-success/50 bg-success/10 text-success'
  if (status === 'missing_required') return 'border-danger/50 bg-danger/10 text-danger'
  return 'border-border-glow/40 bg-bg-base/30 text-text-muted'
}

function certText(status) {
  if (status === 'expired') return 'abgelaufen'
  if (status === 'soon') return 'bald ablaufend'
  if (status === 'ok') return 'ok'
  if (status === 'missing_required') return 'fehlt (Pflicht)'
  return 'fehlt (optional)'
}

function normalize(text) {
  return String(text || '').toLowerCase()
}

function readableError(error) {
  const detail = error?.response?.data?.detail
  if (Array.isArray(detail)) return detail.map((x) => x?.msg || JSON.stringify(x)).join(' | ')
  if (detail && typeof detail === 'object') return JSON.stringify(detail)
  if (detail) return String(detail)
  return error?.message || 'unbekannt'
}

function formatDateTime(value) {
  if (!value) return '—'
  const dt = new Date(value)
  if (Number.isNaN(dt.getTime())) return String(value)
  return dt.toLocaleString('de-DE')
}

export function DocumentsPage() {
  const qc = useQueryClient()
  const [q, setQ] = useState('')
  const [ownerFilter, setOwnerFilter] = useState('all')
  const [invoiceDraftById, setInvoiceDraftById] = useState({})
  const [invoiceNotice, setInvoiceNotice] = useState('')
  const [expandedRows, setExpandedRows] = useState({})
  const [selectedDocId, setSelectedDocId] = useState(null)
  const [viewerBlobUrl, setViewerBlobUrl] = useState('')
  const [viewerLoading, setViewerLoading] = useState(false)
  const [viewerError, setViewerError] = useState('')

  const docsQuery = useQuery({
    queryKey: ['documents-list-classic'],
    queryFn: () => documentsApi.list({ limit: 1000 }),
  })
  const docTypesQuery = useQuery({
    queryKey: ['documents-types-classic'],
    queryFn: documentsApi.documentTypes,
  })
  const contractorsQuery = useQuery({
    queryKey: ['contractors-docs-classic'],
    queryFn: contractorsApi.list,
  })
  const invoicesQuery = useQuery({
    queryKey: ['documents-invoices-classic'],
    queryFn: () => documentsApi.listInvoices({ limit: 1000 }),
  })

  const invoiceUpdateMutation = useMutation({
    mutationFn: ({ documentId, payload }) => documentsApi.upsertInvoice(documentId, payload),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['documents-invoices-classic'] })
      setInvoiceNotice('Rechnungsdaten gespeichert.')
    },
    onError: (error) => setInvoiceNotice(`Speichern fehlgeschlagen: ${readableError(error)}`),
  })
  const invoicePushMutation = useMutation({
    mutationFn: ({ documentId, payload }) => documentsApi.pushInvoice(documentId, payload),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['documents-invoices-classic'] })
      setInvoiceNotice('Buchhaltungsbutler Push gestartet.')
    },
    onError: (error) => setInvoiceNotice(`Push fehlgeschlagen: ${readableError(error)}`),
  })

  const docTypeMap = useMemo(() => {
    const map = new Map()
    for (const row of docTypesQuery.data || []) map.set(String(row.id), row)
    return map
  }, [docTypesQuery.data])

  const contractorMap = useMemo(() => {
    const map = new Map()
    for (const row of contractorsQuery.data || []) map.set(String(row.id), row)
    return map
  }, [contractorsQuery.data])

  const rows = useMemo(() => {
    const query = q.trim().toLowerCase()
    return (docsQuery.data || []).filter((row) => {
      if (row.owner_kind === 'mail_stage') return false
      if (ownerFilter !== 'all' && row.owner_kind !== ownerFilter) return false
      const owner = contractorMap.get(String(row.owner_id))
      const type = docTypeMap.get(String(row.document_type_id))
      if (!query) return true
      return [
        row.original_filename,
        row.reference_no,
        row.owner_kind,
        row.content_hash,
        row.ocr_text,
        row.translation_text_de,
        type?.label_de,
        type?.code,
        owner?.contractor_name,
        owner?.contractor_first_name,
      ]
        .map((x) => normalize(x))
        .join(' ')
        .includes(query)
    })
  }, [q, ownerFilter, docsQuery.data, contractorMap, docTypeMap])

  const selectedDoc = useMemo(
    () => rows.find((row) => row.id === selectedDocId) || null,
    [rows, selectedDocId],
  )
  const docById = useMemo(() => {
    const map = new Map()
    for (const row of docsQuery.data || []) map.set(String(row.id), row)
    return map
  }, [docsQuery.data])
  const invoiceRows = useMemo(() => {
    return (invoicesQuery.data || []).map((row) => ({
      ...row,
      document: docById.get(String(row.document_id)) || null,
    }))
  }, [invoicesQuery.data, docById])

  function setInvoiceDraftValue(rowId, key, value) {
    setInvoiceDraftById((prev) => ({
      ...prev,
      [rowId]: {
        ...(prev[rowId] || {}),
        [key]: value,
      },
    }))
  }

  function getInvoiceDraftValue(row, key, fallback = '') {
    const draft = invoiceDraftById[row.id] || {}
    if (Object.prototype.hasOwnProperty.call(draft, key)) return draft[key]
    const value = row[key]
    return value == null ? fallback : value
  }

  function buildInvoicePayload(row, overrides = {}) {
    const draft = invoiceDraftById[row.id] || {}
    const sender_type = draft.sender_type ?? row.sender_type ?? null
    const sender_reference_id = draft.sender_reference_id ?? row.sender_reference_id ?? null
    const paid_status = draft.paid_status ?? row.paid_status ?? 'open'
    const is_booked = typeof draft.is_booked === 'boolean' ? draft.is_booked : Boolean(row.is_booked)
    const classification_status = draft.classification_status ?? row.classification_status ?? 'not_finalized'
    return {
      sender_type,
      sender_reference_id: sender_reference_id || null,
      paid_status,
      is_booked,
      booked_at: is_booked ? (row.booked_at || new Date().toISOString()) : null,
      classification_status,
      ...overrides,
    }
  }

  useEffect(() => {
    if (!selectedDocId) return undefined
    const onEscape = (event) => {
      if (event.key === 'Escape') setSelectedDocId(null)
    }
    window.addEventListener('keydown', onEscape)
    return () => window.removeEventListener('keydown', onEscape)
  }, [selectedDocId])

  useEffect(() => {
    if (!selectedDocId) {
      setViewerLoading(false)
      setViewerError('')
      setViewerBlobUrl((prev) => {
        if (prev) URL.revokeObjectURL(prev)
        return ''
      })
      return undefined
    }

    let cancelled = false
    setViewerLoading(true)
    setViewerError('')
    documentsApi
      .fileBlob(selectedDocId)
      .then(({ blob }) => {
        if (cancelled) return
        const nextUrl = URL.createObjectURL(blob)
        setViewerBlobUrl((prev) => {
          if (prev) URL.revokeObjectURL(prev)
          return nextUrl
        })
        setViewerLoading(false)
      })
      .catch((err) => {
        if (cancelled) return
        setViewerError(readableError(err))
        setViewerLoading(false)
      })

    return () => {
      cancelled = true
    }
  }, [selectedDocId])

  return (
    <div className="flex flex-col gap-6">
      <header>
        <p className="text-xs uppercase tracking-[0.32em] text-text-muted">Dokumente</p>
        <h1 className="mt-2 font-display text-3xl tracking-[0.16em] uppercase">Nachweise SU</h1>
        <p className="mt-2 text-sm text-text-muted">
          Übersicht klassischer Dokumente mit Popup-Viewer, Ablauf-Farbmarken und OCR/Übersetzungsdaten.
        </p>
      </header>

      <section className="askb-card p-5">
        <div className="grid gap-3 md:grid-cols-3">
          <label className="flex flex-col gap-1 md:col-span-2">
            <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Suche</span>
            <input
              className="askb-input"
              value={q}
              onChange={(event) => setQ(event.target.value)}
              placeholder="Datei, Typ, Subunternehmer, OCR, Übersetzung …"
            />
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Besitzer</span>
            <select
              className="askb-input"
              value={ownerFilter}
              onChange={(event) => setOwnerFilter(event.target.value)}
            >
              <option value="all">Alle</option>
              <option value="contractor">Subunternehmer</option>
              <option value="customer">Kunden</option>
              <option value="supplier">Lieferanten</option>
              <option value="none">Ohne Zuordnung</option>
            </select>
          </label>
        </div>

        <div className="mt-3 text-xs text-text-muted">
          Treffer: <span className="text-text-primary">{rows.length}</span> / Gesamt:{' '}
          <span className="text-text-primary">{(docsQuery.data || []).length}</span>
        </div>
      </section>

      <section className="askb-card p-5">
        <p className="text-xs uppercase tracking-[0.24em] text-text-muted">Dokumentenliste</p>
        {docsQuery.isLoading && <p className="mt-3 text-sm text-text-muted">Lade Nachweisliste…</p>}
        {docsQuery.isError && (
          <p className="mt-3 text-sm text-danger">
            Fehler beim Laden: {readableError(docsQuery.error)}
          </p>
        )}
        {!docsQuery.isLoading && !docsQuery.isError && (
          <div className="mt-3 overflow-x-auto">
            <table className="w-full min-w-[1100px] table-fixed border-collapse text-xs">
              <colgroup>
                <col className="w-[30%]" />
                <col className="w-[18%]" />
                <col className="w-[17%]" />
                <col className="w-[11%]" />
                <col className="w-[10%]" />
                <col className="w-[14%]" />
              </colgroup>
              <thead className="bg-bg-elev/60 text-text-muted uppercase tracking-[0.16em]">
                <tr className="border-b border-border-glow/60">
                  <th className="px-2 py-2 text-left">Datei</th>
                  <th className="px-2 py-2 text-left">Besitzer</th>
                  <th className="px-2 py-2 text-left">Typ</th>
                  <th className="px-2 py-2 text-left">Ablaufdatum</th>
                  <th className="px-2 py-2 text-left">Status</th>
                  <th className="px-2 py-2 text-left">Viewer</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((doc) => {
                  const status = expiryStatus(doc.valid_until)
                  const owner = contractorMap.get(String(doc.owner_id))
                  const type = docTypeMap.get(String(doc.document_type_id))
                  const expanded = Boolean(expandedRows[doc.id])
                  return (
                    <Fragment key={doc.id}>
                      <tr
                        className="cursor-pointer border-b border-border-glow/40 align-top hover:bg-bg-elev/30"
                        onClick={() =>
                          setExpandedRows((prev) => ({ ...prev, [doc.id]: !prev[doc.id] }))
                        }
                      >
                        <td className="px-2 py-2 text-text-primary">
                          <p className="break-words leading-5">{doc.original_filename || '—'}</p>
                          <p className="mt-1 text-text-faint">{doc.reference_no || '—'}</p>
                        </td>
                        <td className="px-2 py-2 text-text-muted">
                          <p>{doc.owner_kind || '—'}</p>
                          <p className="break-words">{owner ? `${owner.contractor_name} ${owner.contractor_first_name || ''}`.trim() : doc.owner_id || '—'}</p>
                        </td>
                        <td className="px-2 py-2 text-text-muted">
                          <p>{type?.label_de || type?.code || doc.document_type_id}</p>
                          <p className="text-text-faint">{doc.review_status || '—'}</p>
                        </td>
                        <td className="px-2 py-2 text-text-muted">{formatDate(doc.valid_until)}</td>
                        <td className="px-2 py-2">
                          <span className={`inline-flex rounded border px-2 py-0.5 text-[10px] uppercase tracking-[0.14em] ${certColor(status)}`}>
                            {certText(status)}
                          </span>
                        </td>
                        <td className="px-2 py-2">
                          <button
                            type="button"
                            className="rounded border border-accent-soft/60 px-2 py-1 text-[10px] uppercase tracking-[0.16em] text-text-primary hover:bg-accent-soft/10"
                            onClick={(event) => {
                              event.stopPropagation()
                              setSelectedDocId(doc.id)
                            }}
                          >
                            Popup
                          </button>
                        </td>
                      </tr>
                      {expanded && (
                        <tr className="border-b border-border-glow/40 bg-bg-elev/30">
                          <td colSpan={6} className="px-3 py-3">
                            <div className="grid gap-3 md:grid-cols-2">
                              <div className="rounded border border-border-glow bg-bg-base/30 p-3">
                                <p className="text-[10px] uppercase tracking-[0.18em] text-text-muted">Polnisch (OCR)</p>
                                <p className="mt-1 max-h-40 overflow-auto whitespace-pre-wrap text-xs text-text-muted">
                                  {doc.ocr_text || '—'}
                                </p>
                              </div>
                              <div className="rounded border border-border-glow bg-bg-base/30 p-3">
                                <p className="text-[10px] uppercase tracking-[0.18em] text-text-muted">Deutsch (Übersetzung)</p>
                                <p className="mt-1 max-h-40 overflow-auto whitespace-pre-wrap text-xs text-text-muted">
                                  {doc.translation_text_de || '—'}
                                </p>
                              </div>
                            </div>
                            {doc.sharepoint_web_url && (
                              <div className="mt-3 rounded border border-border-glow bg-bg-base/30 p-3">
                                <p className="text-[10px] uppercase tracking-[0.18em] text-text-muted">SharePoint Link</p>
                                <a
                                  className="mt-1 inline-block break-all text-xs text-accent-soft underline"
                                  href={doc.sharepoint_web_url}
                                  target="_blank"
                                  rel="noreferrer"
                                  onClick={(event) => event.stopPropagation()}
                                >
                                  {doc.sharepoint_web_url}
                                </a>
                              </div>
                            )}
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  )
                })}
                {!rows.length && (
                  <tr>
                    <td colSpan={6} className="px-2 py-4 text-sm text-text-muted">
                      Keine passenden Einträge.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="askb-card p-5">
        <p className="text-xs uppercase tracking-[0.24em] text-text-muted">Documents-Rechnung / Buchhaltungsbutler</p>
        {invoicesQuery.isLoading && <p className="mt-3 text-sm text-text-muted">Lade Rechnungsdaten…</p>}
        {invoicesQuery.isError && (
          <p className="mt-3 text-sm text-danger">
            Fehler beim Laden: {readableError(invoicesQuery.error)}
          </p>
        )}
        {!!invoiceNotice && <p className="mt-3 text-xs text-text-muted">{invoiceNotice}</p>}
        {!invoicesQuery.isLoading && !invoicesQuery.isError && (
          <div className="mt-3 overflow-x-auto">
            <table className="w-full min-w-[1600px] table-fixed border-collapse text-xs">
              <colgroup>
                <col className="w-[18%]" />
                <col className="w-[9%]" />
                <col className="w-[11%]" />
                <col className="w-[11%]" />
                <col className="w-[10%]" />
                <col className="w-[9%]" />
                <col className="w-[9%]" />
                <col className="w-[8%]" />
                <col className="w-[9%]" />
                <col className="w-[10%]" />
                <col className="w-[16%]" />
              </colgroup>
              <thead className="bg-bg-elev/60 text-text-muted uppercase tracking-[0.16em]">
                <tr className="border-b border-border-glow/60">
                  <th className="px-2 py-2 text-left">Dokument</th>
                  <th className="px-2 py-2 text-left">Sender-Typ</th>
                  <th className="px-2 py-2 text-left">Sender Ref-ID</th>
                  <th className="px-2 py-2 text-left">Stage-II</th>
                  <th className="px-2 py-2 text-left">Rechnungs-Nr</th>
                  <th className="px-2 py-2 text-left">Wert</th>
                  <th className="px-2 py-2 text-left">Bezahlt</th>
                  <th className="px-2 py-2 text-left">Verbucht</th>
                  <th className="px-2 py-2 text-left">BB Sync</th>
                  <th className="px-2 py-2 text-left">Letzter Push</th>
                  <th className="px-2 py-2 text-left">Aktionen</th>
                </tr>
              </thead>
              <tbody>
                {invoiceRows.map((row) => (
                  <tr key={row.id} className="border-b border-border-glow/40 align-top">
                    <td className="px-2 py-2 text-text-primary">
                      <p className="break-words">{row.document?.original_filename || row.document_id}</p>
                      <p className="text-text-muted">BB-ID: {row.bb_external_id || '—'}</p>
                    </td>
                    <td className="px-2 py-2">
                      <select
                        className="askb-input"
                        value={getInvoiceDraftValue(row, 'sender_type', '')}
                        onChange={(event) => setInvoiceDraftValue(row.id, 'sender_type', event.target.value || null)}
                      >
                        <option value="">—</option>
                        <option value="subunternehmer">subunternehmer</option>
                        <option value="lieferant">lieferant</option>
                        <option value="kunde">kunde</option>
                      </select>
                    </td>
                    <td className="px-2 py-2">
                      <input
                        className="askb-input"
                        value={getInvoiceDraftValue(row, 'sender_reference_id', '')}
                        placeholder="UUID"
                        onChange={(event) => setInvoiceDraftValue(row.id, 'sender_reference_id', event.target.value || null)}
                      />
                    </td>
                    <td className="px-2 py-2">
                      <select
                        className="askb-input"
                        value={getInvoiceDraftValue(row, 'classification_status', 'not_finalized')}
                        onChange={(event) => setInvoiceDraftValue(row.id, 'classification_status', event.target.value)}
                      >
                        <option value="not_finalized">not_finalized</option>
                        <option value="finalized">finalized</option>
                      </select>
                    </td>
                    <td className="px-2 py-2 text-text-primary">{row.invoice_nr || '—'}</td>
                    <td className="px-2 py-2 text-text-primary">{row.value_euro ?? '—'}</td>
                    <td className="px-2 py-2">
                      <select
                        className="askb-input"
                        value={getInvoiceDraftValue(row, 'paid_status', 'open')}
                        onChange={(event) => setInvoiceDraftValue(row.id, 'paid_status', event.target.value)}
                      >
                        <option value="open">offen</option>
                        <option value="partial">teilbezahlt</option>
                        <option value="paid">bezahlt</option>
                      </select>
                    </td>
                    <td className="px-2 py-2">
                      <label className="flex items-center gap-2 text-text-primary">
                        <input
                          type="checkbox"
                          checked={Boolean(getInvoiceDraftValue(row, 'is_booked', Boolean(row.is_booked)))}
                          onChange={(event) => setInvoiceDraftValue(row.id, 'is_booked', event.target.checked)}
                        />
                        {Boolean(getInvoiceDraftValue(row, 'is_booked', Boolean(row.is_booked))) ? 'ja' : 'nein'}
                      </label>
                    </td>
                    <td className="px-2 py-2 text-text-primary">{row.bb_sync_status || '—'}</td>
                    <td className="px-2 py-2 text-text-muted">
                      <p>Stage-II: {row.classification_status || 'not_finalized'}</p>
                      <p>{formatDateTime(row.bb_last_push_at)}</p>
                      <p className="break-words text-danger">{row.bb_last_error || ''}</p>
                    </td>
                    <td className="px-2 py-2">
                      <button
                        type="button"
                        className="mb-1 rounded border border-border-glow/60 px-2 py-1 text-[10px] uppercase tracking-[0.16em] text-text-primary hover:bg-bg-base/30"
                        onClick={() =>
                          invoiceUpdateMutation.mutate({
                            documentId: row.document_id,
                            payload: buildInvoicePayload(row),
                          })
                        }
                        disabled={invoiceUpdateMutation.isPending}
                      >
                        Rechnungsdaten speichern
                      </button>
                      <button
                        type="button"
                        className="mb-1 ml-1 rounded border border-success/60 px-2 py-1 text-[10px] uppercase tracking-[0.16em] text-success hover:bg-success/10"
                        onClick={() =>
                          invoiceUpdateMutation.mutate({
                            documentId: row.document_id,
                            payload: buildInvoicePayload(row, { classification_status: 'finalized' }),
                          })
                        }
                        disabled={invoiceUpdateMutation.isPending}
                      >
                        Klassifizierung abschließen
                      </button>
                      <button
                        type="button"
                        className="rounded border border-accent-soft/60 px-2 py-1 text-[10px] uppercase tracking-[0.16em] text-text-primary hover:bg-accent-soft/10"
                        onClick={() =>
                          invoicePushMutation.mutate({
                            documentId: row.document_id,
                            payload: { path: 'invoices/import', dry_run: false },
                          })
                        }
                        disabled={
                          invoicePushMutation.isPending ||
                          getInvoiceDraftValue(row, 'classification_status', row.classification_status || 'not_finalized') !== 'finalized'
                        }
                        title={
                          getInvoiceDraftValue(row, 'classification_status', row.classification_status || 'not_finalized') !== 'finalized'
                            ? 'Push erst nach finaler Klassifizierung möglich.'
                            : ''
                        }
                      >
                        Push to Buchhaltungsbutler
                      </button>
                    </td>
                  </tr>
                ))}
                {!invoiceRows.length && (
                  <tr>
                    <td colSpan={11} className="px-2 py-4 text-sm text-text-muted">
                      Keine Rechnungsdatensätze vorhanden.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {selectedDocId && (
        <div
          className="fixed inset-0 z-40 flex items-center justify-center bg-black/70 p-4"
          onClick={() => setSelectedDocId(null)}
        >
          <section
            className="askb-card max-h-[92vh] w-full max-w-6xl overflow-auto p-5"
            onClick={(event) => event.stopPropagation()}
          >
            <div className="flex items-center justify-between border-b border-border-glow pb-2">
              <div>
                <p className="text-xs uppercase tracking-[0.24em] text-text-muted">Dokumentenviewer</p>
                <p className="mt-1 text-sm text-text-primary">{selectedDoc?.original_filename || 'Dokument'}</p>
              </div>
              <div className="flex items-center gap-2">
                {viewerBlobUrl && (
                  <a
                    className="rounded border border-accent-soft/60 px-3 py-1 text-[10px] uppercase tracking-[0.16em] text-text-primary hover:bg-accent-soft/10"
                    href={viewerBlobUrl}
                    download={selectedDoc?.original_filename || 'dokument'}
                  >
                    Download
                  </a>
                )}
                <button
                  type="button"
                  className="rounded border border-border-glow/60 px-3 py-1 text-[10px] uppercase tracking-[0.16em] text-text-muted hover:text-text-primary"
                  onClick={() => setSelectedDocId(null)}
                >
                  Schließen
                </button>
              </div>
            </div>
            <div className="mt-3 grid gap-3 md:grid-cols-2">
              <div className="rounded border border-border-glow bg-bg-base/30 p-3">
                <p className="text-[10px] uppercase tracking-[0.18em] text-text-muted">Polnisch (OCR)</p>
                <p className="mt-1 max-h-36 overflow-auto whitespace-pre-wrap text-xs text-text-muted">
                  {selectedDoc?.ocr_text || '—'}
                </p>
              </div>
              <div className="rounded border border-border-glow bg-bg-base/30 p-3">
                <p className="text-[10px] uppercase tracking-[0.18em] text-text-muted">Deutsch (Übersetzung)</p>
                <p className="mt-1 max-h-36 overflow-auto whitespace-pre-wrap text-xs text-text-muted">
                  {selectedDoc?.translation_text_de || '—'}
                </p>
              </div>
            </div>
            <div className="mt-3 rounded border border-border-glow/40 bg-bg-base/20 p-2">
              {viewerLoading && (
                <p className="px-2 py-3 text-sm text-text-muted">Datei wird geladen…</p>
              )}
              {!viewerLoading && viewerError && (
                <p className="px-2 py-3 text-sm text-danger">{viewerError}</p>
              )}
              {!viewerLoading && !viewerError && viewerBlobUrl && (
                <iframe
                  title="document-viewer"
                  src={viewerBlobUrl}
                  className="h-[68vh] w-full"
                />
              )}
            </div>
          </section>
        </div>
      )}
    </div>
  )
}
