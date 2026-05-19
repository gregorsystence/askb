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

const CONTRACTOR_EDIT_FIELDS = [
  { key: 'contractor_name', label: 'Nachname' },
  { key: 'contractor_first_name', label: 'Vorname' },
  { key: 'contractor_phone', label: 'Telefon' },
  { key: 'contractor_email', label: 'E-Mail' },
  { key: 'contractor_sstart', label: 'Start (YYYY-MM-DD)' },
  { key: 'contractor_street', label: 'Straße' },
  { key: 'contractor_house_number', label: 'Hausnummer' },
  { key: 'contractor_postal_code', label: 'PLZ' },
  { key: 'contractor_city', label: 'Ort' },
  { key: 'contractor_country', label: 'Land' },
  { key: 'contractor_contract_nr_germany', label: 'Vertragsnummer DE' },
  { key: 'contractor_contract_nr_poland', label: 'Vertragsnummer PL' },
  { key: 'contractor_tax_id_pl_nip', label: 'NIP' },
  { key: 'contractor_notes', label: 'Notizen' },
]

const INVOICE_DOCUMENT_TYPES = new Set(['subcontractor_invoice', 'supplier_invoice'])

function preferredDocumentName(doc) {
  return doc?.new_filename || doc?.original_filename || '—'
}

function normalizeContractorValue(field, value) {
  const trimmed = String(value ?? '').trim()
  if (!trimmed) return null
  if (field === 'contractor_email') return trimmed.toLowerCase()
  return trimmed
}

function getInvoiceFilename(invoiceRow) {
  return invoiceRow.document_stored_name || invoiceRow.document_file_name || '—'
}

export function SubunternehmerPage() {
  const qc = useQueryClient()
  const { data, isLoading, isError, error } = useQuery({
    queryKey: ['contractors'],
    queryFn: contractorsApi.list,
  })
  const docsQuery = useQuery({
    queryKey: ['documents-sub-list'],
    queryFn: () => documentsApi.list({ limit: 1000, storage_data_table: 'documents' }),
  })
  const invoicesQuery = useQuery({
    queryKey: ['documents-invoices-sub-list'],
    queryFn: () => documentsApi.listInvoices({ limit: 1000, sender_type: 'subunternehmer' }),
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
  const saveContractorFieldMutation = useMutation({
    mutationFn: ({ contractorId, payload }) => contractorsApi.update(contractorId, payload),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['contractors'] })
      setNotice('Subunternehmer-Feld gespeichert.')
    },
  })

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

  const invoicesByContractor = useMemo(() => {
    const map = new Map()
    for (const row of invoicesQuery.data || []) {
      if (!row.sender_reference_id) continue
      const arr = map.get(String(row.sender_reference_id)) || []
      arr.push(row)
      map.set(String(row.sender_reference_id), arr)
    }
    return map
  }, [invoicesQuery.data])

  const updateFilter = (key, value) => {
    setFilters((prev) => ({ ...prev, [key]: value }))
  }

  const toggleRow = (id) => {
    setOpenRows((prev) => ({ ...prev, [id]: !prev[id] }))
  }

  const saveField = async (contractorId, field, value) => {
    const payload = { [field]: normalizeContractorValue(field, value) }
    return saveContractorFieldMutation.mutateAsync({ contractorId, payload })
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
                        onSaveField={saveField}
                        contractorDocs={documentsByContractor.get(String(item.id)) || []}
                        contractorInvoices={invoicesByContractor.get(String(item.id)) || []}
                        docTypeMap={docTypeMap}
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
    </div>
  )

}

function FragmentRows({
  contractor,
  isOpen,
  onToggle,
  onToggleActive,
  activeSaving,
  onSaveField,
  contractorDocs,
  contractorInvoices,
  docTypeMap,
}) {
  const [fieldState, setFieldState] = useState({})
  const [selectedDocId, setSelectedDocId] = useState(null)
  const [selectedInvoiceId, setSelectedInvoiceId] = useState(null)

  const invoiceDocIds = useMemo(() => new Set(contractorInvoices.map((row) => row.document_id)), [contractorInvoices])
  const generalDocs = useMemo(
    () => contractorDocs.filter((doc) => !invoiceDocIds.has(doc.id) && !INVOICE_DOCUMENT_TYPES.has(docTypeMap.get(String(doc.document_type_id))?.code)),
    [contractorDocs, docTypeMap, invoiceDocIds],
  )

  const preferredDocId = generalDocs[0]?.id || null
  const preferredInvoiceId = contractorInvoices[0]?.id || null
  const knownDocIds = useMemo(() => {
    const out = new Set()
    for (const row of contractorInvoices) out.add(row.document_id)
    for (const row of generalDocs) out.add(row.id)
    return out
  }, [contractorInvoices, generalDocs])
  const effectiveSelectedDocId = selectedDocId && knownDocIds.has(selectedDocId) ? selectedDocId : preferredDocId
  const knownInvoiceIds = useMemo(() => new Set(contractorInvoices.map((row) => row.id)), [contractorInvoices])
  const effectiveSelectedInvoiceId = selectedInvoiceId && knownInvoiceIds.has(selectedInvoiceId) ? selectedInvoiceId : preferredInvoiceId
  const selectedKind = effectiveSelectedInvoiceId ? 'invoice' : (effectiveSelectedDocId ? 'document' : null)
  const docBlobQuery = useQuery({
    queryKey: ['sub-contractor-doc-blob', selectedKind, effectiveSelectedDocId, effectiveSelectedInvoiceId],
    queryFn: () => {
      if (selectedKind === 'invoice' && effectiveSelectedInvoiceId) {
        return documentsApi.invoiceFileBlob(effectiveSelectedInvoiceId)
      }
      return documentsApi.fileBlob(effectiveSelectedDocId)
    },
    enabled: Boolean(selectedKind && (effectiveSelectedInvoiceId || effectiveSelectedDocId)),
  })
  const viewerBlobUrl = useMemo(() => {
    if (!docBlobQuery.data?.blob) return ''
    return URL.createObjectURL(docBlobQuery.data.blob)
  }, [docBlobQuery.data])
  useEffect(() => {
    return () => {
      if (viewerBlobUrl) URL.revokeObjectURL(viewerBlobUrl)
    }
  }, [viewerBlobUrl])

  const currentDocName = useMemo(() => {
    const invoice = contractorInvoices.find((row) => row.id === effectiveSelectedInvoiceId)
    if (invoice) return getInvoiceFilename(invoice)
    const doc = generalDocs.find((row) => row.id === effectiveSelectedDocId)
    return preferredDocumentName(doc)
  }, [contractorInvoices, generalDocs, effectiveSelectedDocId, effectiveSelectedInvoiceId])

  const setFieldMode = (key, patch) => {
    setFieldState((prev) => ({ ...prev, [key]: { ...(prev[key] || {}), ...patch } }))
  }

  const enterEdit = (field) => {
    if (activeSaving) return
    setFieldMode(field, {
      mode: 'edit',
      draft: contractor[field] == null ? '' : String(contractor[field]),
      error: '',
    })
  }

  const cancelEdit = (field) => {
    setFieldMode(field, { mode: 'view', draft: '', error: '' })
  }

  const saveField = async (field) => {
    const state = fieldState[field] || {}
    const draft = state.draft ?? (contractor[field] == null ? '' : String(contractor[field]))
    setFieldMode(field, { mode: 'saving', error: '' })
    try {
      await onSaveField(contractor.id, field, draft)
      setFieldMode(field, { mode: 'saved', error: '' })
      window.setTimeout(() => {
        setFieldMode(field, { mode: 'view', error: '' })
      }, 1200)
    } catch (err) {
      setFieldMode(field, { mode: 'error', error: readableError(err) })
    }
  }

  const renderEditableField = (field) => {
    const state = fieldState[field.key] || { mode: 'view', draft: '', error: '' }
    const displayValue = contractor[field.key] == null || contractor[field.key] === '' ? '—' : String(contractor[field.key])
    const isEditing = state.mode === 'edit' || state.mode === 'error'
    const isSaving = state.mode === 'saving'
    return (
      <div key={field.key} className="rounded border border-border-glow/40 bg-bg-base/20 p-2">
        <p className="text-[10px] uppercase tracking-[0.12em] text-text-muted">{field.label}</p>
        {isEditing ? (
          <>
            <input
              className="askb-input mt-1 h-9"
              autoFocus
              value={state.draft ?? ''}
              disabled={isSaving}
              onClick={(event) => event.stopPropagation()}
              onChange={(event) => setFieldMode(field.key, { draft: event.target.value })}
              onKeyDown={(event) => {
                event.stopPropagation()
                if (event.key === 'Enter') {
                  event.preventDefault()
                  saveField(field.key)
                }
                if (event.key === 'Escape') {
                  event.preventDefault()
                  cancelEdit(field.key)
                }
              }}
            />
            {state.error && <p className="mt-1 text-[11px] text-danger">{state.error}</p>}
          </>
        ) : (
          <button
            type="button"
            className="mt-1 w-full text-left text-sm text-text-primary hover:text-accent-soft"
            onClick={(event) => {
              event.stopPropagation()
              enterEdit(field.key)
            }}
          >
            {displayValue}
          </button>
        )}
        <p className="mt-1 text-[10px] uppercase tracking-[0.12em] text-text-faint">
          {isSaving ? 'saving' : state.mode === 'saved' ? 'saved' : state.mode === 'error' ? 'error' : 'view'}
        </p>
      </div>
    )
  }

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
            <div className="grid gap-4 xl:grid-cols-[52%_48%]">
              <div className="rounded border border-border-glow bg-bg-base/30 p-3">
                <p className="text-[10px] uppercase tracking-[0.2em] text-text-faint">Dokumente</p>
                <div className="mt-2 space-y-2">
                  <div>
                    <p className="text-[10px] uppercase tracking-[0.12em] text-text-muted">
                      Rechnungen ({contractorInvoices.length})
                    </p>
                    {!contractorInvoices.length ? (
                      <p className="mt-1 text-xs text-text-muted">Keine Rechnungen vorhanden.</p>
                    ) : (
                      <div className="mt-1 max-h-36 overflow-auto rounded border border-border-glow/30">
                        <table className="w-full text-xs">
                          <tbody>
                            {contractorInvoices.map((row) => (
                              <tr key={row.id} className="border-t border-border-glow/20">
                                <td className="px-2 py-1 text-text-primary">{getInvoiceFilename(row)}</td>
                                <td className="px-2 py-1 text-text-muted">{row.invoice_date || '—'}</td>
                                <td className="px-2 py-1">
                                  <button
                                    type="button"
                                    className="rounded border border-accent-soft/60 px-2 py-1 text-[10px] uppercase tracking-[0.16em] text-text-primary hover:bg-accent-soft/10"
                                    onClick={(event) => {
                                      event.stopPropagation()
                                      setSelectedInvoiceId(row.id)
                                      setSelectedDocId(null)
                                    }}
                                  >
                                    Viewer
                                  </button>
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </div>
                  <div>
                    <p className="text-[10px] uppercase tracking-[0.12em] text-text-muted">
                      Allgemeine Dokumente ({generalDocs.length})
                    </p>
                    {!generalDocs.length ? (
                      <p className="mt-1 text-xs text-text-muted">Keine allgemeinen Dokumente vorhanden.</p>
                    ) : (
                      <div className="mt-1 max-h-36 overflow-auto rounded border border-border-glow/30">
                        <table className="w-full text-xs">
                          <tbody>
                            {generalDocs.map((doc) => {
                              const status = docStatus(doc.valid_until)
                              const type = docTypeMap.get(String(doc.document_type_id))
                              return (
                                <tr key={doc.id} className="border-t border-border-glow/20">
                                  <td className="px-2 py-1 text-text-primary">{preferredDocumentName(doc)}</td>
                                  <td className="px-2 py-1 text-text-muted">{type?.label_de || type?.code || '—'}</td>
                                  <td className="px-2 py-1">
                                    <span
                                      className={`inline-flex rounded border px-2 py-0.5 text-[10px] uppercase tracking-[0.12em] ${docStatusClass(status)}`}
                                    >
                                      {docStatusText(status)}
                                    </span>
                                  </td>
                                  <td className="px-2 py-1">
                                    <button
                                      type="button"
                                      className="rounded border border-accent-soft/60 px-2 py-1 text-[10px] uppercase tracking-[0.16em] text-text-primary hover:bg-accent-soft/10"
                                      onClick={(event) => {
                                        event.stopPropagation()
                                        setSelectedDocId(doc.id)
                                        setSelectedInvoiceId(null)
                                      }}
                                    >
                                      Viewer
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
                <div className="mt-3 rounded border border-border-glow/40 bg-bg-base/20 p-2">
                  {!selectedKind ? (
                    <p className="text-xs text-text-muted">Kein Dokument ausgewählt.</p>
                  ) : (
                    <>
                      <p className="mb-2 text-xs text-text-muted">{currentDocName}</p>
                      {docBlobQuery.isLoading && (
                        <p className="mb-2 text-xs text-text-muted">Datei wird geladen…</p>
                      )}
                      {docBlobQuery.isError && (
                        <p className="mb-2 text-xs text-danger">
                          Viewer-Fehler: {readableError(docBlobQuery.error)}
                        </p>
                      )}
                      {viewerBlobUrl ? (
                        <iframe
                          title={`contractor-inline-viewer-${contractor.id}`}
                          src={viewerBlobUrl}
                          className="h-[460px] w-full bg-white"
                        />
                      ) : (
                        <p className="text-xs text-text-muted">Keine Viewer-Vorschau verfügbar.</p>
                      )}
                    </>
                  )}
                </div>
              </div>

              <div className="rounded border border-border-glow bg-bg-base/30 p-3">
                <p className="mb-2 text-[10px] uppercase tracking-[0.2em] text-text-faint">
                  Werte (Inline editierbar)
                </p>
                <div className="grid gap-2 md:grid-cols-2">
                  {CONTRACTOR_EDIT_FIELDS.map((field) => renderEditableField(field))}
                </div>
              </div>
            </div>
          </td>
        </tr>
      )}
    </>
  )
}
