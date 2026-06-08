import { Fragment, useCallback, useEffect, useMemo, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { contractorsApi, documentsApi } from '../lib/api'
import { suscheineApi } from '../lib/suscheine'
import { ensurePdfBlob } from '../lib/blobUtils'
import { ReclassifyDialog } from '../tools/reclassify/ReclassifyDialog'
import { DocumentViewSwitcher, looksPolishOriginal } from '../features/document-viewer/DocumentViewSwitcher'
import {
  InlineEditDateField,
  InlineEditSelectField,
  useInlineFieldEdit,
} from '../features/inline-edit'

function formatDate(value) {
  if (!value) return '—'
  const raw = String(value)
  const iso = raw.includes('T') ? raw.split('T')[0] : raw
  const parts = iso.split('-')
  if (parts.length === 3) {
    const [y, m, d] = parts
    if (y && m && d) return `${d.padStart(2, '0')}.${m.padStart(2, '0')}.${y}`
  }
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return raw
  const dd = String(date.getDate()).padStart(2, '0')
  const mm = String(date.getMonth() + 1).padStart(2, '0')
  const yyyy = date.getFullYear()
  return `${dd}.${mm}.${yyyy}`
}

function stripMarkdownBold(text) {
  return String(text || '').replace(/\*\*/g, '')
}

function ownerKindLabel(kind) {
  if (kind === 'contractor') return 'Subunternehmer'
  if (kind === 'supplier') return 'Lieferant'
  if (kind === 'customer') return 'Kunde'
  if (kind === 'none') return 'Ohne Zuordnung'
  return kind || '—'
}

function reviewStatusLabel(status) {
  const map = {
    imported: 'importiert',
    extracted: 'extrahiert',
    classified: 'klassifiziert',
    matched: 'gematcht',
    ambiguous: 'mehrdeutig',
    missing_context: 'Kontext fehlt',
    validated: 'validiert',
    rejected: 'abgelehnt',
  }
  return map[status] || status || '—'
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
  if (status === 'n/a') return 'border-border-glow/40 bg-bg-base/30 text-text-muted'
  if (status === 'expired') return 'border-danger/50 bg-danger/10 text-danger'
  if (status === 'soon') return 'border-warning/50 bg-warning/15 text-warning'
  if (status === 'ok') return 'border-success/50 bg-success/10 text-success'
  if (status === 'missing_required') return 'border-danger/50 bg-danger/10 text-danger'
  return 'border-border-glow/40 bg-bg-base/30 text-text-muted'
}

function certText(status) {
  if (status === 'n/a') return 'ohne Ablauf'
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

function fileStatusLabel(status) {
  if (status === 'ok' || status === 'ok_fallback') return 'Datei ok'
  if (status === 'missing_file') return 'Datei fehlt'
  return status || '—'
}

function contractorDisplayName(owner) {
  if (!owner) return '—'
  return `${owner.contractor_first_name || ''} ${owner.contractor_name || ''}`.trim() || '—'
}

function displayFilename(doc) {
  return doc?.new_filename || doc?.original_filename || '—'
}

function documentTypeLabel(doc, docTypeMap) {
  const type = docTypeMap.get(String(doc.document_type_id))
  return type?.label_de || type?.code || '—'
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

function MetaField({ label, value }) {
  return (
    <div className="min-w-0">
      <p className="text-[10px] uppercase tracking-[0.14em] text-text-muted">{label}</p>
      <p className="mt-0.5 break-words text-sm text-text-primary">{value || '—'}</p>
    </div>
  )
}

function documentTypeHasExpiry(doc, docTypeMap) {
  const type = docTypeMap.get(String(doc.document_type_id))
  return type?.has_expiry !== false
}

function ExpandedSuScheinePanel({ doc, docTypeMap, docTypeOptions, owner, editor, fileBlobLoader }) {
  const germanText = stripMarkdownBold(doc.translation_text_de)
  const polishText = String(doc.ocr_text || '')
  const showPolish = looksPolishOriginal(polishText) && polishText.trim() !== germanText.trim()
  const hasExpiry = documentTypeHasExpiry(doc, docTypeMap)

  return (
    <div className="grid gap-4 xl:grid-cols-[58%_42%]">
      <DocumentViewSwitcher
        doc={doc}
        fileBlobLoader={fileBlobLoader}
        germanText={germanText}
        polishText={polishText}
        showPolish={showPolish}
        minContentHeight={960}
        textRows={42}
      />
      <div className="space-y-3">
        <p className="text-[10px] uppercase tracking-[0.18em] text-text-muted">Bearbeitbare Felder</p>
        <div className="grid gap-2 sm:grid-cols-2">
          <InlineEditDateField
            editor={editor}
            recordId={doc.id}
            field="issue_date"
            label="Ausstellungsdatum"
            value={doc.issue_date}
          />
          <InlineEditDateField
            editor={editor}
            recordId={doc.id}
            field="valid_from"
            label="Gültig ab"
            value={doc.valid_from}
          />
          {hasExpiry ? (
            <InlineEditDateField
              editor={editor}
              recordId={doc.id}
              field="valid_until"
              label="Gültig bis"
              value={doc.valid_until}
            />
          ) : null}
          <div className="sm:col-span-2">
            <InlineEditSelectField
              editor={editor}
              recordId={doc.id}
              field="document_type_id"
              label="Dokumenttyp"
              value={doc.document_type_id ? String(doc.document_type_id) : ''}
              options={docTypeOptions}
              formatDisplay={(val) => {
                const type = docTypeMap.get(String(val))
                return type?.label_de || type?.code || '—'
              }}
            />
          </div>
        </div>
        <p className="text-[10px] uppercase tracking-[0.18em] text-text-muted">Dokumentinformationen</p>
        <ExpandedDocumentMeta doc={doc} docTypeMap={docTypeMap} owner={owner} />
      </div>
    </div>
  )
}

function ExpandedDocumentMeta({ doc, docTypeMap, owner }) {
  const hasExpiry = documentTypeHasExpiry(doc, docTypeMap)
  const fields = [
    ['Dateiname', displayFilename(doc)],
    ['Original', doc.original_filename],
    ['Dokumenttyp', documentTypeLabel(doc, docTypeMap)],
    ['Validierung', reviewStatusLabel(doc.review_status)],
    ['Referenz', doc.reference_no],
    ['Besitzer', ownerKindLabel(doc.owner_kind)],
    ['Name', contractorDisplayName(owner)],
    ['Erfassung', formatDate(doc.created_at)],
    ['Ausstellungsdatum', formatDate(doc.issue_date)],
    ['Gültig ab', formatDate(doc.valid_from)],
    ...(hasExpiry ? [['Gültig bis', formatDate(doc.valid_until)]] : []),
    ['Dateistatus', fileStatusLabel(doc.file_status)],
    ['Quelle', doc.source],
    ['MIME', doc.mime_type],
    ['Größe', doc.size_bytes ? `${doc.size_bytes} B` : null],
    ['Hash', doc.content_hash],
    ['Pfad', doc.resolved_file_path || doc.file_path],
    ['SharePoint', doc.sharepoint_copy_status],
  ]

  return (
    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
      {fields.map(([label, value]) => (
        <MetaField key={label} label={label} value={value} />
      ))}
      {doc.sharepoint_web_url ? (
        <div className="min-w-0 sm:col-span-2">
          <p className="text-[10px] uppercase tracking-[0.14em] text-text-muted">SharePoint Link</p>
          <a
            className="mt-0.5 inline-block break-all text-sm text-accent-soft underline"
            href={doc.sharepoint_web_url}
            target="_blank"
            rel="noreferrer"
            onClick={(event) => event.stopPropagation()}
          >
            {doc.sharepoint_web_url}
          </a>
        </div>
      ) : null}
    </div>
  )
}

export function SuScheinePage() {
  const qc = useQueryClient()
  const [q, setQ] = useState('')
  const [ownerFilter, setOwnerFilter] = useState('contractor')
  const [expandedRows, setExpandedRows] = useState({})
  const [selectedDocId, setSelectedDocId] = useState(null)
  const [viewerBlobUrl, setViewerBlobUrl] = useState('')
  const [viewerLoading, setViewerLoading] = useState(false)
  const [viewerError, setViewerError] = useState('')
  const [reclassifyDoc, setReclassifyDoc] = useState(null)

  const fileBlobLoader = useCallback((id) => documentsApi.fileBlob(id), [])

  const inlineEdit = useInlineFieldEdit({
    onSave: async ({ recordId, field, value }) => {
      const payload = { [field]: value ?? null }
      await documentsApi.patch(recordId, payload)
      await qc.invalidateQueries({ queryKey: ['suscheine-list'] })
    },
    parsers: {
      parseFieldValue: (_field, draft) => (draft === '' ? null : draft),
    },
    formatError: readableError,
  })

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

  const docTypeOptions = useMemo(
    () =>
      (docTypesQuery.data || []).map((row) => ({
        value: String(row.id),
        label: row.label_de || row.code || String(row.id),
      })),
    [docTypesQuery.data],
  )

  const rows = useMemo(() => {
    const query = q.trim().toLowerCase()
    return (docsQuery.data || []).filter((row) => {
      if (row.owner_kind === 'mail_stage') return false
      const owner = contractorMap.get(String(row.owner_id))
      const type = docTypeMap.get(String(row.document_type_id))
      if (!query) return true
      return [
        row.original_filename,
        row.new_filename,
        row.reference_no,
        row.content_hash,
        row.ocr_text,
        row.translation_text_de,
        type?.label_de,
        type?.code,
        contractorDisplayName(owner),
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
      .then(({ blob, contentType }) => {
        if (cancelled) return
        const filename = selectedDoc?.new_filename || selectedDoc?.original_filename || ''
        const nextUrl = URL.createObjectURL(ensurePdfBlob(blob, { filename, contentType }))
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
            <table className="w-full min-w-[1100px] table-fixed border-collapse text-xs">
              <colgroup>
                <col className="w-[14%]" />
                <col className="w-[18%]" />
                <col className="w-[12%]" />
                <col className="w-[9%]" />
                <col className="w-[9%]" />
                <col className="w-[9%]" />
                <col className="w-[8%]" />
                <col className="w-[7%]" />
                <col className="w-[7%]" />
                <col className="w-[7%]" />
              </colgroup>
              <thead className="bg-bg-elev/60 text-text-muted uppercase tracking-[0.16em]">
                <tr className="border-b border-border-glow/60">
                  <th className="px-2 py-2 text-left">Besitzer</th>
                  <th className="px-2 py-2 text-left">Dateiname</th>
                  <th className="px-2 py-2 text-left">Typ</th>
                  <th className="px-2 py-2 text-left">Ausstellung</th>
                  <th className="px-2 py-2 text-left">Gültig ab</th>
                  <th className="px-2 py-2 text-left">Gültig bis</th>
                  <th className="px-2 py-2 text-left">Status</th>
                  <th className="px-2 py-2 text-left">Datei</th>
                  <th className="px-2 py-2 text-left">Viewer</th>
                  <th className="px-2 py-2 text-left">Aktion</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((doc) => {
                  const owner = contractorMap.get(String(doc.owner_id))
                  const expanded = Boolean(expandedRows[doc.id])
                  const hasExpiry = documentTypeHasExpiry(doc, docTypeMap)
                  const expiry = hasExpiry ? expiryStatus(doc.valid_until) : 'n/a'
                  return (
                    <Fragment key={doc.id}>
                      <tr
                        className="cursor-pointer border-b border-border-glow/40 align-top hover:bg-bg-elev/30"
                        onClick={() => {
                          inlineEdit.resetAllFields()
                          setExpandedRows((prev) => ({ ...prev, [doc.id]: !prev[doc.id] }))
                        }}
                      >
                        <td className="px-2 py-2.5">
                          <p className="text-sm font-semibold leading-snug text-text-primary">
                            {contractorDisplayName(owner)}
                          </p>
                          <p className="mt-1 text-[10px] uppercase tracking-[0.12em] text-text-muted">
                            {ownerKindLabel(doc.owner_kind)}
                          </p>
                        </td>
                        <td className="px-2 py-2.5 text-sm leading-snug text-text-primary">
                          <p className="break-words">{displayFilename(doc)}</p>
                        </td>
                        <td className="px-2 py-2.5">
                          <p className="text-sm font-semibold leading-snug text-text-primary">
                            {documentTypeLabel(doc, docTypeMap)}
                          </p>
                          <p className="mt-1 text-[10px] uppercase tracking-[0.12em] text-text-muted">
                            {reviewStatusLabel(doc.review_status)}
                          </p>
                        </td>
                        <td className="px-2 py-2.5">
                          <p className="text-sm font-semibold text-text-primary">{formatDate(doc.issue_date)}</p>
                          <p className="mt-1 text-[10px] text-text-muted">Erfassung {formatDate(doc.created_at)}</p>
                        </td>
                        <td className="px-2 py-2.5 text-sm font-semibold text-text-primary">{formatDate(doc.valid_from)}</td>
                        <td className="px-2 py-2.5 text-sm font-semibold text-text-primary">
                          {hasExpiry ? formatDate(doc.valid_until) : '—'}
                        </td>
                        <td className="px-2 py-2.5">
                          <span className={`inline-flex rounded border px-2 py-0.5 text-[10px] uppercase tracking-[0.14em] ${certColor(expiry)}`}>
                            {certText(expiry)}
                          </span>
                        </td>
                        <td className="px-2 py-2.5">{fileStatusBadge(doc.file_status)}</td>
                        <td className="px-2 py-2.5">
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
                        <td className="px-2 py-2.5">
                          <button
                            type="button"
                            className="rounded border border-accent-soft/60 px-2 py-1 text-[10px] uppercase tracking-[0.12em] text-text-primary hover:bg-accent-soft/10"
                            onClick={(event) => {
                              event.stopPropagation()
                              setReclassifyDoc(doc)
                            }}
                          >
                            Reklass.
                          </button>
                        </td>
                      </tr>
                      {expanded && (
                        <tr className="border-b border-border-glow/40 bg-bg-elev/30">
                          <td colSpan={10} className="px-3 py-4">
                            <ExpandedSuScheinePanel
                              doc={doc}
                              docTypeMap={docTypeMap}
                              docTypeOptions={docTypeOptions}
                              owner={owner}
                              editor={inlineEdit}
                              fileBlobLoader={fileBlobLoader}
                            />
                            <div className="mt-3">
                              <button
                                type="button"
                                className="rounded border border-accent-soft/60 px-3 py-1 text-[10px] uppercase tracking-[0.16em] text-text-primary hover:bg-accent-soft/10"
                                onClick={(event) => {
                                  event.stopPropagation()
                                  setReclassifyDoc(doc)
                                }}
                              >
                                Neuklassifizieren
                              </button>
                            </div>
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  )
                })}
                {!rows.length && (
                  <tr>
                    <td colSpan={9} className="px-2 py-4 text-sm text-text-muted">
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
                <p className="mt-1 text-sm text-text-primary">{displayFilename(selectedDoc)}</p>
              </div>
              <div className="flex items-center gap-2">
                {viewerBlobUrl && (
                  <a
                    className="rounded border border-accent-soft/60 px-3 py-1 text-[10px] uppercase tracking-[0.16em] text-text-primary hover:bg-accent-soft/10"
                    href={viewerBlobUrl}
                    download={selectedDoc?.new_filename || selectedDoc?.original_filename || 'dokument'}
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
            <div className="mt-3 grid gap-3 lg:grid-cols-2">
              <div className="rounded border border-border-glow bg-bg-base/40 p-3">
                <p className="text-[10px] uppercase tracking-[0.18em] text-text-muted">Deutsch (Übersetzung)</p>
                <textarea
                  readOnly
                  value={stripMarkdownBold(selectedDoc?.translation_text_de) || '—'}
                  rows={Math.max(4, stripMarkdownBold(selectedDoc?.translation_text_de || '—').split('\n').length + 1)}
                  className="mt-2 w-full resize-none overflow-hidden border-0 bg-transparent p-0 text-sm leading-relaxed text-text-primary outline-none"
                />
              </div>
              <div className="rounded border border-border-glow bg-bg-base/40 p-3">
                <p className="mb-3 text-[10px] uppercase tracking-[0.18em] text-text-muted">Dokumentinformationen</p>
                <ExpandedDocumentMeta
                  doc={selectedDoc}
                  docTypeMap={docTypeMap}
                  owner={contractorMap.get(String(selectedDoc?.owner_id))}
                />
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

      <ReclassifyDialog
        open={Boolean(reclassifyDoc)}
        onClose={() => setReclassifyDoc(null)}
        title="Nachweis rekklassifizieren"
        subtitle={
          reclassifyDoc
            ? `${displayFilename(reclassifyDoc)} · ${contractorDisplayName(contractorMap.get(String(reclassifyDoc.owner_id)))}`
            : ''
        }
        scope="committed-document"
        targetId={reclassifyDoc?.id || ''}
        initialDocumentTypeCode={docTypeMap.get(String(reclassifyDoc?.document_type_id || ''))?.code || ''}
        initialEntityKind={reclassifyDoc?.owner_kind === 'contractor' ? 'subunternehmer' : reclassifyDoc?.owner_kind || 'unknown'}
        initialPrematchEntityId={reclassifyDoc?.owner_id || ''}
        onApplied={() => qc.invalidateQueries({ queryKey: ['suscheine-list'] })}
      />
    </div>
  )
}
