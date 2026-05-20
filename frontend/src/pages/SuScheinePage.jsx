import { Fragment, useEffect, useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { contractorsApi, documentsApi } from '../lib/api'
import { suscheineApi } from '../lib/suscheine'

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

function fileStatusBadge(status) {
  if (status === 'ok' || status === 'ok_fallback') {
    return <span className="rounded border border-success/50 px-2 py-0.5 text-[10px] uppercase tracking-wider text-success">Datei ok</span>
  }
  if (status === 'missing_file') {
    return <span className="rounded border border-danger/50 px-2 py-0.5 text-[10px] uppercase tracking-wider text-danger">Datei fehlt</span>
  }
  return <span className="rounded border border-border-glow/60 px-2 py-0.5 text-[10px] uppercase tracking-wider text-text-muted">{status || '—'}</span>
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

export function SuScheinePage() {
  const [q, setQ] = useState('')
  const [ownerFilter, setOwnerFilter] = useState('all')
  const [expandedRows, setExpandedRows] = useState({})
  const [selectedDocId, setSelectedDocId] = useState(null)
  const [viewerBlobUrl, setViewerBlobUrl] = useState('')
  const [viewerLoading, setViewerLoading] = useState(false)
  const [viewerError, setViewerError] = useState('')

  const docsQuery = useQuery({
    queryKey: ['suscheine-list', ownerFilter, q],
    queryFn: () =>
      suscheineApi.list({
        limit: 1000,
        owner_kind: ownerFilter === 'all' ? undefined : ownerFilter,
        q: q.trim() || undefined,
      }),
  })
  const docTypesQuery = useQuery({
    queryKey: ['documents-types-classic'],
    queryFn: documentsApi.documentTypes,
  })
  const contractorsQuery = useQuery({
    queryKey: ['contractors-docs-classic'],
    queryFn: contractorsApi.list,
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
  }, [q, docsQuery.data, contractorMap, docTypeMap])

  const selectedDoc = useMemo(
    () => rows.find((row) => row.id === selectedDocId) || null,
    [rows, selectedDocId],
  )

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
    suscheineApi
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
          Subunternehmer-Nachweise (Scheine) mit Pfadstatus, Popup-Viewer und OCR/Übersetzungsdaten.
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
        <p className="text-xs uppercase tracking-[0.24em] text-text-muted">Scheine-Liste</p>
        {docsQuery.isLoading && <p className="mt-3 text-sm text-text-muted">Lade Nachweisliste…</p>}
        {docsQuery.isError && (
          <p className="mt-3 text-sm text-danger">
            Fehler beim Laden: {readableError(docsQuery.error)}
          </p>
        )}
        {!docsQuery.isLoading && !docsQuery.isError && (
          <div className="mt-3 overflow-x-auto">
            <table className="w-full min-w-[1200px] table-fixed border-collapse text-xs">
              <colgroup>
                <col className="w-[26%]" />
                <col className="w-[16%]" />
                <col className="w-[15%]" />
                <col className="w-[10%]" />
                <col className="w-[10%]" />
                <col className="w-[10%]" />
                <col className="w-[13%]" />
              </colgroup>
              <thead className="bg-bg-elev/60 text-text-muted uppercase tracking-[0.16em]">
                <tr className="border-b border-border-glow/60">
                  <th className="px-2 py-2 text-left">Datei</th>
                  <th className="px-2 py-2 text-left">Besitzer</th>
                  <th className="px-2 py-2 text-left">Typ</th>
                  <th className="px-2 py-2 text-left">Ablaufdatum</th>
                  <th className="px-2 py-2 text-left">Status</th>
                  <th className="px-2 py-2 text-left">Datei</th>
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
                        <td className="px-2 py-2">{fileStatusBadge(doc.file_status)}</td>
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
                          <td colSpan={7} className="px-3 py-3">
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
                    <td colSpan={7} className="px-2 py-4 text-sm text-text-muted">
                      Keine passenden Einträge.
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
