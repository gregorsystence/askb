import { useEffect, useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Card } from '../components/ui/Card'
import { contractorsApi, documentsApi } from '../lib/api'

function StatusBadge({ active }) {
  return (
    <span
      className={[
        'inline-flex rounded px-2 py-0.5 text-[10px] uppercase tracking-[0.22em]',
        active
          ? 'border border-success/40 bg-success/15 text-success'
          : 'border border-danger/40 bg-danger/15 text-danger',
      ].join(' ')}
    >
      {active ? 'Aktiv' : 'Inaktiv'}
    </span>
  )
}

function formatDate(value) {
  if (!value) return '—'
  const d = new Date(value)
  if (Number.isNaN(d.getTime())) return value
  return d.toLocaleDateString('de-DE')
}

function contractsText(contractor) {
  const de = contractor.contractor_contract_nr_germany || '—'
  const pl = contractor.contractor_contract_nr_poland || '—'
  return `DE: ${de} | PL: ${pl}`
}

function docStatus(validUntil) {
  if (!validUntil) return 'ok'
  const d = new Date(validUntil)
  if (Number.isNaN(d.getTime())) return 'ok'
  const diff = Math.floor((d.getTime() - Date.now()) / 86400000)
  if (diff < 0) return 'expired'
  if (diff <= 30) return 'soon'
  return 'ok'
}

function docStatusClass(status) {
  if (status === 'expired') return 'border-danger/50 bg-danger/10 text-danger'
  if (status === 'soon') return 'border-warning/50 bg-warning/15 text-warning'
  return 'border-success/50 bg-success/10 text-success'
}

function docStatusText(status) {
  if (status === 'expired') return 'abgelaufen'
  if (status === 'soon') return 'bald ablaufend'
  return 'ok'
}

function readableError(error) {
  const detail = error?.response?.data?.detail
  if (Array.isArray(detail)) return detail.map((x) => x?.msg || JSON.stringify(x)).join(' | ')
  if (detail && typeof detail === 'object') return JSON.stringify(detail)
  if (detail) return String(detail)
  return error?.message || 'Unbekannter Fehler'
}

export function SubunternehmerPage() {
  const qc = useQueryClient()
  const { data, isLoading, isError, error } = useQuery({
    queryKey: ['contractors'],
    queryFn: contractorsApi.list,
  })
  const docsQuery = useQuery({
    queryKey: ['documents-sub-list'],
    queryFn: () => documentsApi.list({ limit: 1000 }),
  })
  const docTypesQuery = useQuery({
    queryKey: ['documents-types-sub-list'],
    queryFn: documentsApi.documentTypes,
  })
  const [openRows, setOpenRows] = useState({})
  const [filters, setFilters] = useState({
    name: '',
    firstName: '',
    phone: '',
    email: '',
    status: 'all',
  })
  const [notice, setNotice] = useState('')
  const [selectedDocId, setSelectedDocId] = useState(null)
  const [viewerBlobUrl, setViewerBlobUrl] = useState('')
  const [viewerLoading, setViewerLoading] = useState(false)
  const [viewerError, setViewerError] = useState('')

  const toggleActiveMutation = useMutation({
    mutationFn: ({ row, active }) => contractorsApi.update(row.id, { contractor_active: active }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['contractors'] })
      setNotice('Aktiv-Status gespeichert.')
    },
    onError: (err) => setNotice(`Status-Update fehlgeschlagen: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`),
  })

  const filteredRows = useMemo(() => {
    const rows = data ?? []
    return rows.filter((c) => {
      const statusOk =
        filters.status === 'all' ||
        (filters.status === 'active' && c.contractor_active) ||
        (filters.status === 'inactive' && !c.contractor_active)

      const nameOk = (c.contractor_name || '')
        .toLowerCase()
        .includes(filters.name.trim().toLowerCase())
      const firstNameOk = (c.contractor_first_name || '')
        .toLowerCase()
        .includes(filters.firstName.trim().toLowerCase())
      const phoneOk = (c.contractor_phone || '')
        .toLowerCase()
        .includes(filters.phone.trim().toLowerCase())
      const emailOk = (c.contractor_email || '')
        .toLowerCase()
        .includes(filters.email.trim().toLowerCase())

      return statusOk && nameOk && firstNameOk && phoneOk && emailOk
    })
  }, [data, filters])

  const docTypeMap = useMemo(() => {
    const map = new Map()
    for (const row of docTypesQuery.data || []) map.set(String(row.id), row)
    return map
  }, [docTypesQuery.data])

  const documentsByContractor = useMemo(() => {
    const map = new Map()
    for (const row of docsQuery.data || []) {
      if (row.owner_kind !== 'contractor' || !row.owner_id) continue
      const arr = map.get(String(row.owner_id)) || []
      arr.push(row)
      map.set(String(row.owner_id), arr)
    }
    return map
  }, [docsQuery.data])

  const selectedDoc = useMemo(
    () => (docsQuery.data || []).find((row) => row.id === selectedDocId) || null,
    [docsQuery.data, selectedDocId],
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

  const updateFilter = (key, value) => {
    setFilters((prev) => ({ ...prev, [key]: value }))
  }

  const toggleRow = (id) => {
    setOpenRows((prev) => ({ ...prev, [id]: !prev[id] }))
  }

  return (
    <div className="flex flex-col gap-6">
      <header>
        <p className="text-xs uppercase tracking-[0.32em] text-text-muted">Subunternehmer</p>
        <h1 className="mt-2 font-display text-3xl tracking-[0.16em] uppercase">
          Liste
        </h1>
        <p className="mt-2 text-sm text-text-muted">
          Aufklappbare Uebersicht mit den wichtigsten Stammdaten.
        </p>
      </header>

      {notice && (
        <p className="rounded border border-border-glow/40 bg-bg-elev/30 px-3 py-2 text-xs text-text-muted">
          {notice}
        </p>
      )}

      {isLoading && (
        <Card title="Laedt Daten...">
          <p className="text-sm text-text-muted">Subunternehmer werden geladen.</p>
        </Card>
      )}

      {isError && (
        <Card title="Fehler beim Laden">
          <p className="text-sm text-danger">
            {readableError(error)}
          </p>
        </Card>
      )}

      {!isLoading && !isError && (
        <>
          <div className="text-xs uppercase tracking-[0.2em] text-text-muted">
            Treffer: {filteredRows.length} / {data?.length ?? 0}
          </div>

          <section className="askb-card p-0">
            <div className="overflow-x-auto">
              <table className="min-w-[1080px] w-full border-collapse text-sm">
                <thead className="bg-bg-elev/60 text-text-muted">
                  <tr className="border-b border-border-glow text-[10px] uppercase tracking-[0.22em]">
                    <th className="px-3 py-2 text-left">Name</th>
                    <th className="px-3 py-2 text-left">Vorname</th>
                    <th className="px-3 py-2 text-left">Telefon</th>
                    <th className="px-3 py-2 text-left">E-Mail</th>
                    <th className="px-3 py-2 text-left">Start</th>
                    <th className="px-3 py-2 text-left">Vertragsnummern</th>
                    <th className="px-3 py-2 text-left">Status</th>
                  </tr>
                  <tr className="border-b border-border-glow bg-bg-base/40">
                    <th className="px-2 py-2">
                      <input
                        className="askb-input py-1.5 text-xs"
                        value={filters.name}
                        onChange={(e) => updateFilter('name', e.target.value)}
                        placeholder="Filter Name"
                      />
                    </th>
                    <th className="px-2 py-2">
                      <input
                        className="askb-input py-1.5 text-xs"
                        value={filters.firstName}
                        onChange={(e) => updateFilter('firstName', e.target.value)}
                        placeholder="Filter Vorname"
                      />
                    </th>
                    <th className="px-2 py-2">
                      <input
                        className="askb-input py-1.5 text-xs"
                        value={filters.phone}
                        onChange={(e) => updateFilter('phone', e.target.value)}
                        placeholder="Filter Telefon"
                      />
                    </th>
                    <th className="px-2 py-2">
                      <input
                        className="askb-input py-1.5 text-xs"
                        value={filters.email}
                        onChange={(e) => updateFilter('email', e.target.value)}
                        placeholder="Filter E-Mail"
                      />
                    </th>
                    <th className="px-2 py-2" />
                    <th className="px-2 py-2" />
                    <th className="px-2 py-2">
                      <select
                        className="askb-input py-1.5 text-xs"
                        value={filters.status}
                        onChange={(e) => updateFilter('status', e.target.value)}
                      >
                        <option value="all">Alle</option>
                        <option value="active">Aktiv</option>
                        <option value="inactive">Inaktiv</option>
                      </select>
                    </th>
                  </tr>
                </thead>

                <tbody>
                  {filteredRows.map((item) => {
                    const isOpen = !!openRows[item.id]
                    return (
                      <FragmentRows
                        key={item.id}
                        contractor={item}
                        isOpen={isOpen}
                        onToggle={() => toggleRow(item.id)}
                        onToggleActive={(active) => toggleActiveMutation.mutate({ row: item, active })}
                        activeSaving={toggleActiveMutation.isPending}
                        contractorDocs={documentsByContractor.get(String(item.id)) || []}
                        docTypeMap={docTypeMap}
                        onOpenViewer={(docId) => setSelectedDocId(docId)}
                      />
                    )
                  })}
                </tbody>
              </table>
            </div>
          </section>

          {filteredRows.length === 0 && (
            <Card title="Keine Eintraege">
              <p className="text-sm text-text-muted">Keine Subunternehmer fuer den Filter gefunden.</p>
            </Card>
          )}
        </>
      )}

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
            <div className="mt-3 rounded border border-border-glow/40 bg-bg-base/20 p-2">
              {viewerLoading && (
                <p className="px-2 py-3 text-sm text-text-muted">Datei wird geladen…</p>
              )}
              {!viewerLoading && viewerError && (
                <p className="px-2 py-3 text-sm text-danger">{viewerError}</p>
              )}
              {!viewerLoading && !viewerError && viewerBlobUrl && (
                <>
                  <div className="mb-3 grid gap-3 md:grid-cols-2">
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
                  <iframe
                    title="contractor-document-viewer"
                    src={viewerBlobUrl}
                    className="h-[72vh] w-full"
                  />
                  <div className="mt-3">
                    <a
                      className="text-sm text-accent-soft underline"
                      href={viewerBlobUrl}
                      download="dokument"
                    >
                      Original herunterladen
                    </a>
                  </div>
                </>
              )}
            </div>
          </section>
        </div>
      )}
    </div>
  )

}

function FragmentRows({
  contractor,
  isOpen,
  onToggle,
  onToggleActive,
  activeSaving,
  contractorDocs,
  docTypeMap,
  onOpenViewer,
}) {
  return (
    <>
      <tr
        className="cursor-pointer border-b border-border-glow/50 hover:bg-bg-elev/30"
        onClick={onToggle}
      >
        <td className="px-3 py-2 text-text-primary">{contractor.contractor_name || '—'}</td>
        <td className="px-3 py-2 text-text-primary">{contractor.contractor_first_name || '—'}</td>
        <td className="px-3 py-2 text-text-primary">{contractor.contractor_phone || '—'}</td>
        <td className="px-3 py-2">
          {contractor.contractor_email ? (
            <a
              className="askb-link"
              href={`mailto:${contractor.contractor_email}`}
              onClick={(e) => e.stopPropagation()}
            >
              {contractor.contractor_email}
            </a>
          ) : (
            <span className="text-text-primary">—</span>
          )}
        </td>
        <td className="px-3 py-2 text-text-primary">{formatDate(contractor.contractor_sstart)}</td>
        <td className="px-3 py-2 text-text-primary">{contractsText(contractor)}</td>
        <td className="px-3 py-2">
          <label
            className="inline-flex items-center gap-2 text-xs text-text-primary"
            onClick={(event) => event.stopPropagation()}
          >
            <input
              type="checkbox"
              className="accent-accent-soft"
              checked={Boolean(contractor.contractor_active)}
              disabled={activeSaving}
              onChange={(event) => onToggleActive(event.target.checked)}
            />
            <StatusBadge active={contractor.contractor_active} />
          </label>
        </td>
      </tr>

      {isOpen && (
        <tr className="border-b border-border-glow/50 bg-bg-elev/30">
          <td colSpan={7} className="px-3 py-3">
            <div className="grid gap-3 text-sm text-text-muted">
              <div className="rounded border border-border-glow bg-bg-base/30 p-3">
                <p className="text-[10px] uppercase tracking-[0.22em] text-text-faint">Adresse</p>
                <p className="mt-1">
                  {contractor.contractor_street || '—'} {contractor.contractor_house_number || ''},{' '}
                  {contractor.contractor_postal_code || '—'} {contractor.contractor_city || '—'},{' '}
                  {contractor.contractor_country || '—'}
                </p>
              </div>
              <div className="rounded border border-border-glow bg-bg-base/30 p-3">
                <p className="mb-2 text-[10px] uppercase tracking-[0.22em] text-text-faint">
                  Scheine / Dokumente ({contractorDocs.length})
                </p>
                {!contractorDocs.length ? (
                  <p className="text-xs text-text-muted">Keine Dokumente vorhanden.</p>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full min-w-[980px] border-collapse text-xs">
                      <thead className="text-text-muted uppercase tracking-[0.12em]">
                        <tr className="border-b border-border-glow/40">
                          <th className="px-2 py-2 text-left">Datei</th>
                          <th className="px-2 py-2 text-left">Typ</th>
                          <th className="px-2 py-2 text-left">Ablauf</th>
                          <th className="px-2 py-2 text-left">Status</th>
                          <th className="px-2 py-2 text-left">Text (PL)</th>
                          <th className="px-2 py-2 text-left">Übersetzung (DE)</th>
                          <th className="px-2 py-2 text-left">Viewer</th>
                        </tr>
                      </thead>
                      <tbody>
                        {contractorDocs.map((doc) => {
                          const status = docStatus(doc.valid_until)
                          const type = docTypeMap.get(String(doc.document_type_id))
                          return (
                            <tr key={doc.id} className="border-b border-border-glow/30 align-top">
                              <td className="px-2 py-2 text-text-primary">{doc.original_filename || '—'}</td>
                              <td className="px-2 py-2 text-text-muted">
                                {type?.label_de || type?.code || doc.document_type_id}
                              </td>
                              <td className="px-2 py-2 text-text-muted">{formatDate(doc.valid_until)}</td>
                              <td className="px-2 py-2">
                                <span className={`inline-flex rounded border px-2 py-0.5 text-[10px] uppercase tracking-[0.12em] ${docStatusClass(status)}`}>
                                  {docStatusText(status)}
                                </span>
                              </td>
                              <td className="px-2 py-2 text-text-muted">
                                <p className="max-w-[220px] truncate">{doc.ocr_text || '—'}</p>
                              </td>
                              <td className="px-2 py-2 text-text-muted">
                                <p className="max-w-[220px] truncate">{doc.translation_text_de || '—'}</p>
                              </td>
                              <td className="px-2 py-2">
                                <button
                                  type="button"
                                  className="rounded border border-accent-soft/60 px-2 py-1 text-[10px] uppercase tracking-[0.16em] text-text-primary hover:bg-accent-soft/10"
                                  onClick={(event) => {
                                    event.stopPropagation()
                                    onOpenViewer(doc.id)
                                  }}
                                >
                                  Popup
                                </button>
                              </td>
                            </tr>
                          )
                        })}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            </div>
          </td>
        </tr>
      )}
    </>
  )
}
