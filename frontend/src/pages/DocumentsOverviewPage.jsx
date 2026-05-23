import { Fragment, useCallback, useMemo, useState } from 'react'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import {
  contractorsApi,
  customersApi,
  documentsApi,
  documentsOverviewApi,
  invoicesApi,
  suppliersApi,
} from '../lib/api'
import { ReclassifyDialog } from '../tools/reclassify/ReclassifyDialog'
import { DocumentViewSwitcher, looksPolishOriginal } from '../features/document-viewer/DocumentViewSwitcher'

const OWNER_KIND_OPTIONS = [
  { value: 'all', label: 'Alle Besitzer-Typen' },
  { value: 'contractor', label: 'Subunternehmer (Dokument)' },
  { value: 'supplier', label: 'Lieferant (Dokument)' },
  { value: 'customer', label: 'Kunde (Dokument)' },
  { value: 'subunternehmer', label: 'Subunternehmer (Rechnung)' },
  { value: 'lieferant', label: 'Lieferant (Rechnung)' },
]

const ENTITY_KIND_OPTIONS = [
  { value: '', label: 'Alle Arten' },
  { value: 'schein', label: 'Nachweis (Schein)' },
  { value: 'document', label: 'Dokument' },
  { value: 'bank_statement', label: 'Kontoauszug' },
  { value: 'invoice', label: 'Rechnung' },
]

const FILE_STATUS_OPTIONS = [
  { value: '', label: 'Alle Dateien' },
  { value: 'ok', label: 'Datei ok' },
  { value: 'missing', label: 'Datei fehlt' },
]

const ENTITY_KIND_LABELS = {
  schein: 'Nachweis',
  document: 'Dokument',
  bank_statement: 'Kontoauszug',
  invoice: 'Rechnung',
}

const SORT_FIELDS = {
  display_title: 'Titel',
  entity_kind: 'Art',
  owner_label: 'Besitzer',
  document_type_label: 'Dokumenttyp',
  created_at: 'Datum',
  file_status: 'Datei',
}

function readableError(error) {
  const detail = error?.response?.data?.detail
  if (typeof detail === 'string') return detail
  if (detail && typeof detail === 'object') return JSON.stringify(detail)
  return error?.message || 'unbekannt'
}

function formatDate(value) {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return String(value)
  return date.toLocaleDateString('de-DE')
}

function clip(value, max = 48) {
  const text = String(value || '').trim()
  if (!text) return '—'
  if (text.length <= max) return text
  return `${text.slice(0, max)}…`
}

function rowKey(row) {
  return `${row.storage_data_table}:${row.id}`
}

function fileStatusBucket(status) {
  const normalized = String(status || '').trim().toLowerCase()
  if (normalized === 'ok' || normalized === 'ok_fallback') return 'ok'
  if (normalized === 'missing_file' || normalized === 'no_path') return 'missing'
  return normalized || 'unknown'
}

function filePhysicallyOk(row) {
  if (row?.file_exists === true) return true
  return fileStatusBucket(row?.file_status) === 'ok'
}

function fileStatusBadge(row) {
  const ok = filePhysicallyOk(row)
  if (ok) {
    return (
      <span className="rounded border border-success/50 px-2 py-0.5 text-[10px] uppercase tracking-wider text-success">
        Datei ok
      </span>
    )
  }
  if (fileStatusBucket(row?.file_status) === 'missing') {
    return (
      <span className="rounded border border-danger/50 px-2 py-0.5 text-[10px] uppercase tracking-wider text-danger">
        Datei fehlt
      </span>
    )
  }
  return (
    <span className="rounded border border-border-glow/60 px-2 py-0.5 text-[10px] uppercase tracking-wider text-text-muted">
      {row?.file_status || '—'}
    </span>
  )
}

function SortHeader({ label, field, sortField, sortDir, onSort }) {
  const active = sortField === field
  return (
    <th
      className="cursor-pointer select-none px-2 py-2 text-left hover:text-text-primary"
      onClick={() => onSort(field)}
    >
      <span className="inline-flex items-center gap-1">
        {label}
        {active ? <span className="text-accent-soft">{sortDir === 'asc' ? '↑' : '↓'}</span> : null}
      </span>
    </th>
  )
}

function MetaField({ label, value }) {
  return (
    <div className="min-w-0">
      <p className="text-[10px] uppercase tracking-[0.14em] text-text-muted">{label}</p>
      <p className="mt-0.5 break-words text-sm text-text-primary">{value || '—'}</p>
    </div>
  )
}

function OverviewRowViewer({ row }) {
  const loadDocumentBlob = useCallback((id) => documentsApi.fileBlob(id), [])
  const loadInvoiceBlob = useCallback((id) => invoicesApi.invoiceFileBlob(id), [])

  if (row.storage_data_table === 'documents_invoices') {
    const germanText = row.invoice_text_german || row.invoices_text_original || ''
    const polishText = row.invoices_text_original || ''
    const showPolish = looksPolishOriginal(polishText) && polishText.trim() !== germanText.trim()
    return (
      <DocumentViewSwitcher
        doc={row}
        fileBlobLoader={loadInvoiceBlob}
        germanText={germanText}
        polishText={polishText}
        showPolish={showPolish}
        minContentHeight={720}
        textRows={24}
      />
    )
  }

  if (row.storage_data_table === 'documents') {
    const germanText = row.translation_text_de || ''
    const polishText = row.ocr_text || ''
    const showPolish = looksPolishOriginal(polishText) && polishText.trim() !== germanText.trim()
    return (
      <DocumentViewSwitcher
        doc={row}
        fileBlobLoader={loadDocumentBlob}
        germanText={germanText}
        polishText={polishText}
        showPolish={showPolish}
        minContentHeight={720}
        textRows={24}
      />
    )
  }

  return null
}

function ExpandedOverviewPanel({ row }) {
  const fields = [
    ['Art', ENTITY_KIND_LABELS[row.entity_kind] || row.entity_kind || '—'],
    ['Besitzer-Typ', row.owner_kind_label || row.owner_kind || '—'],
    ['Besitzer', row.owner_label || row.owner_id || '—'],
    ['Dokumenttyp', row.document_type_label || '—'],
    ['Referenz', row.reference_no || '—'],
    ['Dateiname', row.original_filename || '—'],
    ['Speicher', row.storage_data_table || '—'],
  ]
  if (row.invoice_direction_label) {
    fields.splice(4, 0, ['Richtung', row.invoice_direction_label])
  }

  return (
    <div className="grid gap-4 xl:grid-cols-[58%_42%]">
      <OverviewRowViewer row={row} />
      <div className="rounded border border-border-glow/40 bg-bg-base/30 p-4">
        <p className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Metadaten</p>
        <div className="mt-3 grid gap-3 sm:grid-cols-2">
          {fields.map(([label, value]) => (
            <MetaField key={label} label={label} value={value} />
          ))}
        </div>
        {row.detail_route ? (
          <Link className="mt-4 inline-block text-xs text-accent-soft underline" to={row.detail_route}>
            Detailseite öffnen
          </Link>
        ) : null}
      </div>
    </div>
  )
}

export function DocumentsOverviewPage() {
  const [ownerKind, setOwnerKind] = useState('all')
  const [ownerId, setOwnerId] = useState('')
  const [entityKind, setEntityKind] = useState('')
  const [documentTypeCode, setDocumentTypeCode] = useState('')
  const [fileStatus, setFileStatus] = useState('')
  const [q, setQ] = useState('')
  const [sortField, setSortField] = useState('created_at')
  const [sortDir, setSortDir] = useState('desc')
  const [expandedRowKey, setExpandedRowKey] = useState(null)
  const [reclassifyRow, setReclassifyRow] = useState(null)

  const docTypesQuery = useQuery({
    queryKey: ['documents-types-overview'],
    queryFn: documentsApi.documentTypes,
  })
  const contractorsQuery = useQuery({
    queryKey: ['contractors-overview'],
    queryFn: contractorsApi.list,
    enabled: ownerKind === 'contractor' || ownerKind === 'subunternehmer',
  })
  const suppliersQuery = useQuery({
    queryKey: ['suppliers-overview'],
    queryFn: suppliersApi.list,
    enabled: ownerKind === 'supplier' || ownerKind === 'lieferant',
  })
  const customersQuery = useQuery({
    queryKey: ['customers-overview'],
    queryFn: customersApi.list,
    enabled: ownerKind === 'customer',
  })

  const overviewQuery = useQuery({
    queryKey: ['documents-overview', ownerKind, ownerId, entityKind, documentTypeCode, fileStatus, q],
    queryFn: () =>
      documentsOverviewApi.list({
        owner_kind: ownerKind === 'all' ? undefined : ownerKind,
        owner_id: ownerId || undefined,
        entity_kind: entityKind || undefined,
        document_type_code: documentTypeCode || undefined,
        file_status: fileStatus || undefined,
        q: q.trim() || undefined,
        limit: 500,
      }),
    placeholderData: keepPreviousData,
  })

  const docTypeOptions = useMemo(
    () =>
      [...(docTypesQuery.data || [])]
        .filter((row) => {
          const storage = String(row.storage_data_table || 'documents').toLowerCase()
          return storage !== 'documents_email' && storage !== 'documents_emails'
        })
        .sort((a, b) => String(a.label_de || a.code).localeCompare(String(b.label_de || b.code), 'de'))
        .map((row) => ({
          value: row.code,
          label: row.label_de || row.code,
          storage: row.storage_data_table || 'documents',
        })),
    [docTypesQuery.data],
  )

  const ownerOptions = useMemo(() => {
    if (ownerKind === 'contractor' || ownerKind === 'subunternehmer') {
      return (contractorsQuery.data || []).map((row) => ({
        value: row.id,
        label: `${row.contractor_name} ${row.contractor_first_name || ''}`.trim(),
      }))
    }
    if (ownerKind === 'supplier' || ownerKind === 'lieferant') {
      return (suppliersQuery.data || []).map((row) => ({
        value: row.id,
        label: row.name || row.company,
      }))
    }
    if (ownerKind === 'customer') {
      return (customersQuery.data || []).map((row) => ({
        value: row.id,
        label: row.company_name,
      }))
    }
    return []
  }, [ownerKind, contractorsQuery.data, suppliersQuery.data, customersQuery.data])

  const rows = useMemo(() => {
    const items = overviewQuery.data?.items || []
    const dir = sortDir === 'asc' ? 1 : -1
    return [...items].sort((a, b) => {
      if (sortField === 'created_at') {
        const av = a.created_at ? new Date(a.created_at).getTime() : 0
        const bv = b.created_at ? new Date(b.created_at).getTime() : 0
        return (av - bv) * dir
      }
      const av = String(a[sortField] || '').toLowerCase()
      const bv = String(b[sortField] || '').toLowerCase()
      if (av === bv) return 0
      return av > bv ? dir : -dir
    })
  }, [overviewQuery.data?.items, sortField, sortDir])

  const effectiveExpandedRowKey =
    expandedRowKey && rows.some((row) => rowKey(row) === expandedRowKey) ? expandedRowKey : null

  function handleSort(field) {
    if (sortField === field) {
      setSortDir((prev) => (prev === 'asc' ? 'desc' : 'asc'))
      return
    }
    setSortField(field)
    setSortDir(field === 'created_at' ? 'desc' : 'asc')
  }

  return (
    <div className="flex flex-col gap-6">
      <header>
        <p className="text-xs uppercase tracking-[0.32em] text-text-muted">Dokumente</p>
        <h1 className="mt-2 font-display text-3xl tracking-[0.16em] uppercase">Gesamtliste</h1>
        <p className="mt-2 text-sm text-text-muted">
          Vereinheitlichte Übersicht über Datei-Dokumente (Nachweise, Rechnungen, Kontoauszüge) — mit Filtern, Sortierung und ausklappbarem Viewer.
        </p>
      </header>

      <section className="askb-card p-5">
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          <label className="flex flex-col gap-1">
            <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Besitzer-Typ</span>
            <select
              className="askb-input"
              value={ownerKind}
              onChange={(event) => {
                setOwnerKind(event.target.value)
                setOwnerId('')
              }}
            >
              {OWNER_KIND_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Besitzer</span>
            <select
              className="askb-input"
              value={ownerId}
              onChange={(event) => setOwnerId(event.target.value)}
              disabled={ownerKind === 'all' || !ownerOptions.length}
            >
              <option value="">Alle</option>
              {ownerOptions.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Art</span>
            <select className="askb-input" value={entityKind} onChange={(event) => setEntityKind(event.target.value)}>
              {ENTITY_KIND_OPTIONS.map((option) => (
                <option key={option.value || 'all'} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Dokumenttyp</span>
            <select
              className="askb-input"
              value={documentTypeCode}
              onChange={(event) => setDocumentTypeCode(event.target.value)}
            >
              <option value="">Alle Typen</option>
              {docTypeOptions.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Datei-Status</span>
            <select className="askb-input" value={fileStatus} onChange={(event) => setFileStatus(event.target.value)}>
              {FILE_STATUS_OPTIONS.map((option) => (
                <option key={option.value || 'all'} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </label>
          <label className="flex flex-col gap-1 md:col-span-2 xl:col-span-1">
            <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Schlagwort</span>
            <input
              className="askb-input"
              value={q}
              onChange={(event) => setQ(event.target.value)}
              placeholder="Titel, Besitzer, Referenz, OCR …"
            />
          </label>
        </div>
        <div className="mt-3 text-xs text-text-muted">
          Treffer: <span className="text-text-primary">{rows.length}</span>
          {overviewQuery.data?.total != null && (
            <>
              {' '}
              / Gesamt gefiltert: <span className="text-text-primary">{overviewQuery.data.total}</span>
            </>
          )}
        </div>
      </section>

      <section className={`askb-card p-5 ${overviewQuery.isFetching ? 'opacity-80' : ''}`}>
        <p className="text-xs uppercase tracking-[0.24em] text-text-muted">Dokumente</p>
        {overviewQuery.isLoading && <p className="mt-3 text-sm text-text-muted">Lade Gesamtliste…</p>}
        {overviewQuery.isError && (
          <p className="mt-3 text-sm text-danger">Fehler: {readableError(overviewQuery.error)}</p>
        )}
        {!overviewQuery.isLoading && !overviewQuery.isError && (
          <div className="mt-3 overflow-x-auto">
            <table className="w-full min-w-[1180px] table-fixed border-collapse text-xs">
              <thead className="bg-bg-elev/60 text-text-muted uppercase tracking-[0.16em]">
                <tr className="border-b border-border-glow/60">
                  <SortHeader label="Titel" field="display_title" sortField={sortField} sortDir={sortDir} onSort={handleSort} />
                  <SortHeader label="Art" field="entity_kind" sortField={sortField} sortDir={sortDir} onSort={handleSort} />
                  <SortHeader label="Besitzer" field="owner_label" sortField={sortField} sortDir={sortDir} onSort={handleSort} />
                  <SortHeader
                    label="Dokumenttyp"
                    field="document_type_label"
                    sortField={sortField}
                    sortDir={sortDir}
                    onSort={handleSort}
                  />
                  <th className="px-2 py-2 text-left">Richtung</th>
                  <SortHeader label="Datum" field="created_at" sortField={sortField} sortDir={sortDir} onSort={handleSort} />
                  <SortHeader label="Datei" field="file_status" sortField={sortField} sortDir={sortDir} onSort={handleSort} />
                  <th className="px-2 py-2 text-left">Aktion</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => {
                  const key = rowKey(row)
                  const expanded = effectiveExpandedRowKey === key
                  return (
                    <Fragment key={key}>
                      <tr
                        className={`cursor-pointer border-b border-border-glow/40 align-top ${
                          expanded ? 'bg-accent/10' : 'hover:bg-bg-elev/30'
                        }`}
                        onClick={() => setExpandedRowKey((prev) => (prev === key ? null : key))}
                      >
                        <td className="px-2 py-2.5">
                          <p className="text-sm leading-snug text-text-primary">{clip(row.display_title, 56)}</p>
                          {row.original_filename && row.original_filename !== row.display_title ? (
                            <p className="mt-1 text-[10px] text-text-muted">{clip(row.original_filename, 52)}</p>
                          ) : null}
                        </td>
                        <td className="px-2 py-2.5">
                          <p className="text-sm font-semibold text-text-primary">
                            {ENTITY_KIND_LABELS[row.entity_kind] || row.entity_kind || '—'}
                          </p>
                        </td>
                        <td className="px-2 py-2.5">
                          <p className="text-sm font-semibold leading-snug text-text-primary">{row.owner_label || '—'}</p>
                          <p className="mt-1 text-[10px] uppercase tracking-[0.12em] text-text-muted">
                            {row.owner_kind_label || row.owner_kind || '—'}
                          </p>
                        </td>
                        <td className="px-2 py-2.5">
                          <p className="text-sm font-semibold leading-snug text-text-primary">
                            {row.document_type_label || '—'}
                          </p>
                        </td>
                        <td className="px-2 py-2.5 text-sm text-text-muted">{row.invoice_direction_label || '—'}</td>
                        <td className="px-2 py-2.5 text-sm text-text-muted">{formatDate(row.created_at)}</td>
                        <td className="px-2 py-2.5">{fileStatusBadge(row)}</td>
                        <td className="px-2 py-2.5">
                          {row.detail_route ? (
                            <Link
                              className="text-accent-soft underline"
                              to={row.detail_route}
                              onClick={(event) => event.stopPropagation()}
                            >
                              Öffnen
                            </Link>
                          ) : (
                            '—'
                          )}
                          <button
                            type="button"
                            className="ml-2 rounded border border-accent-soft/60 px-2 py-1 text-[10px] uppercase tracking-[0.16em] text-text-primary hover:bg-accent-soft/10"
                            onClick={(event) => {
                              event.stopPropagation()
                              setReclassifyRow(row)
                            }}
                          >
                            Neuklassifizieren
                          </button>
                        </td>
                      </tr>
                      {expanded ? (
                        <tr className="border-b border-border-glow/40 bg-bg-elev/30">
                          <td colSpan={8} className="px-3 py-4">
                            <ExpandedOverviewPanel row={row} />
                          </td>
                        </tr>
                      ) : null}
                    </Fragment>
                  )
                })}
                {!rows.length && (
                  <tr>
                    <td colSpan={8} className="px-2 py-4 text-sm text-text-muted">
                      Keine Dokumente für die gewählten Filter.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <ReclassifyDialog
        open={Boolean(reclassifyRow)}
        onClose={() => setReclassifyRow(null)}
        scope="committed-document"
        targetId={reclassifyRow?.id || ''}
        initialDocumentTypeCode={reclassifyRow?.document_type_code || ''}
        initialEntityKind={
          reclassifyRow?.owner_kind === 'contractor'
            ? 'subunternehmer'
            : reclassifyRow?.owner_kind === 'supplier'
              ? 'lieferant'
              : reclassifyRow?.owner_kind === 'customer'
                ? 'kunde'
                : reclassifyRow?.owner_kind || 'unknown'
        }
        initialPrematchEntityId={reclassifyRow?.owner_id || ''}
        initialPrematchLabel={reclassifyRow?.owner_label || ''}
        onApplied={() => overviewQuery.refetch()}
      />
    </div>
  )
}
