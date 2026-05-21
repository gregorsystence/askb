import { useMemo, useState } from 'react'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import {
  contractorsApi,
  customersApi,
  documentsApi,
  documentsOverviewApi,
  suppliersApi,
} from '../lib/api'
import { ReclassifyDialog } from '../tools/reclassify/ReclassifyDialog'

const OWNER_KIND_OPTIONS = [
  { value: 'all', label: 'Alle Besitzer' },
  { value: 'contractor', label: 'Subunternehmer' },
  { value: 'supplier', label: 'Lieferant' },
  { value: 'customer', label: 'Kunde' },
  { value: 'subunternehmer', label: 'Rechnung: Subunternehmer' },
  { value: 'lieferant', label: 'Rechnung: Lieferant' },
]

const ENTITY_LABELS = {
  schein: 'Schein',
  invoice: 'Rechnung',
  email: 'E-Mail',
}

function readableError(error) {
  const detail = error?.response?.data?.detail
  if (typeof detail === 'string') return detail
  if (detail && typeof detail === 'object') return JSON.stringify(detail)
  return error?.message || 'unbekannt'
}

function fileStatusBadge(status) {
  if (status === 'ok' || status === 'ok_fallback') {
    return <span className="text-success">ok</span>
  }
  if (status === 'missing_file') {
    return <span className="text-danger">fehlt</span>
  }
  return <span className="text-text-muted">{status || '—'}</span>
}

export function DocumentsOverviewPage() {
  const [ownerKind, setOwnerKind] = useState('all')
  const [ownerId, setOwnerId] = useState('')
  const [documentTypeId, setDocumentTypeId] = useState('')
  const [q, setQ] = useState('')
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
    enabled: ownerKind === 'customer' || ownerKind === 'kunde',
  })

  const overviewQuery = useQuery({
    queryKey: ['documents-overview', ownerKind, ownerId, documentTypeId, q],
    queryFn: () =>
      documentsOverviewApi.list({
        owner_kind: ownerKind === 'all' ? undefined : ownerKind,
        owner_id: ownerId || undefined,
        document_type_id: documentTypeId || undefined,
        q: q.trim() || undefined,
        limit: 300,
      }),
    placeholderData: keepPreviousData,
  })

  const docTypesByTable = useMemo(() => {
    const groups = new Map()
    for (const row of docTypesQuery.data || []) {
      const key = row.storage_data_table || 'documents'
      if (!groups.has(key)) groups.set(key, [])
      groups.get(key).push(row)
    }
    return groups
  }, [docTypesQuery.data])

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
    if (ownerKind === 'customer' || ownerKind === 'kunde') {
      return (customersQuery.data || []).map((row) => ({
        value: row.id,
        label: row.company_name,
      }))
    }
    return []
  }, [ownerKind, contractorsQuery.data, suppliersQuery.data, customersQuery.data])

  const rows = overviewQuery.data?.items || []

  return (
    <div className="flex flex-col gap-6">
      <header>
        <p className="text-xs uppercase tracking-[0.32em] text-text-muted">Dokumente</p>
        <h1 className="mt-2 font-display text-3xl tracking-[0.16em] uppercase">Gesamtliste</h1>
        <p className="mt-2 text-sm text-text-muted">
          Vereinheitlichte Übersicht über Scheine, Rechnungen und E-Mails mit hierarchischen Filtern.
        </p>
      </header>

      <section className="askb-card p-5">
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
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
            <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Dokumenttyp</span>
            <select
              className="askb-input"
              value={documentTypeId}
              onChange={(event) => setDocumentTypeId(event.target.value)}
            >
              <option value="">Alle Typen</option>
              {[...(docTypesByTable.get('documents') || [])].map((row) => (
                <option key={row.id} value={row.id}>
                  {row.label_de || row.code}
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
              placeholder="Titel, Referenz, OCR …"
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
            <table className="w-full min-w-[1100px] table-fixed border-collapse text-xs">
              <thead className="bg-bg-elev/60 text-text-muted uppercase tracking-[0.16em]">
                <tr className="border-b border-border-glow/60">
                  <th className="px-2 py-2 text-left">Titel</th>
                  <th className="px-2 py-2 text-left">Art</th>
                  <th className="px-2 py-2 text-left">Besitzer</th>
                  <th className="px-2 py-2 text-left">Typ</th>
                  <th className="px-2 py-2 text-left">Datum</th>
                  <th className="px-2 py-2 text-left">Datei</th>
                  <th className="px-2 py-2 text-left">Detail</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr key={`${row.storage_data_table}:${row.id}`} className="border-b border-border-glow/40 align-top">
                    <td className="px-2 py-2 text-text-primary">{row.display_title || '—'}</td>
                    <td className="px-2 py-2 text-text-muted">{ENTITY_LABELS[row.entity_kind] || row.entity_kind}</td>
                    <td className="px-2 py-2 text-text-muted">
                      <p>{row.owner_kind || '—'}</p>
                      <p>{row.owner_label || row.owner_id || '—'}</p>
                    </td>
                    <td className="px-2 py-2 text-text-muted">{row.document_type_label || '—'}</td>
                    <td className="px-2 py-2 text-text-muted">{row.created_at ? new Date(row.created_at).toLocaleDateString('de-DE') : '—'}</td>
                    <td className="px-2 py-2">{fileStatusBadge(row.file_status)}</td>
                    <td className="px-2 py-2">
                      {row.detail_route ? (
                        <Link className="text-accent-soft underline" to={row.detail_route}>
                          Öffnen
                        </Link>
                      ) : (
                        '—'
                      )}
                      {row.storage_data_table !== 'documents_emails' && (
                        <button
                          type="button"
                          className="ml-2 rounded border border-accent-soft/60 px-2 py-1 text-[10px] uppercase tracking-[0.16em] text-text-primary hover:bg-accent-soft/10"
                          onClick={() => setReclassifyRow(row)}
                        >
                          Neuklassifizieren
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
                {!rows.length && (
                  <tr>
                    <td colSpan={7} className="px-2 py-4 text-sm text-text-muted">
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
