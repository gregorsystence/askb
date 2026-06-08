import { useCallback, useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { contractsApi, ordersApi } from '../lib/api'
import { DocumentViewSwitcher } from '../features/document-viewer/DocumentViewSwitcher'

const CONTRACT_SUBTYPE_LABELS = {
  contract: 'Vertrag',
  werkvertrag: 'Werkvertrag',
  rahmenvertrag: 'Rahmenvertrag',
  nda: 'NDA',
  contract_amendment: 'Nachtrag',
  ehs_terms: 'EHS-Bedingungen',
  equipmentliste: 'Equipmentliste',
  agb_subcontractor: 'AGB SU',
  workpackage: 'Arbeitspaket',
}

const SENDER_TYPE_LABELS = {
  subunternehmer: 'Subunternehmer',
  lieferant: 'Lieferant',
  kunde: 'Kunde',
  mandant: 'Mandant',
}

const SP_STATUS_LABELS = {
  done: 'Sharepoint ✓',
  pending: 'SP ausstehend',
  failed: 'SP Fehler',
}

function clip(value, max = 52) {
  const text = String(value || '').trim()
  if (!text) return '—'
  if (text.length <= max) return text
  return `${text.slice(0, max)}…`
}

function formatDate(value) {
  if (!value) return '—'
  try {
    return new Date(value).toLocaleDateString('de-DE')
  } catch {
    return String(value)
  }
}

function fileStatusBadge(row) {
  if (row?.file_exists === true || String(row?.file_status || '') === 'ok') {
    return <span className="rounded bg-success/20 px-1.5 py-0.5 text-[10px] text-success">OK</span>
  }
  return <span className="rounded bg-warning/20 px-1.5 py-0.5 text-[10px] text-warning">Fehlt</span>
}

function sharepointBadge(row) {
  const status = row?.sharepoint_status || 'pending'
  const colorMap = { done: 'text-success', pending: 'text-text-muted', failed: 'text-error' }
  const label = SP_STATUS_LABELS[status] || status
  return (
    <span className={`text-[10px] ${colorMap[status] || 'text-text-muted'}`}>
      {row?.sharepoint_web_url ? (
        <a
          href={row.sharepoint_web_url}
          target="_blank"
          rel="noopener noreferrer"
          className="underline hover:text-accent"
          title={row.sharepoint_web_url}
        >
          {label}
        </a>
      ) : (
        label
      )}
    </span>
  )
}

// Merge contracts + orders into a unified row format
function normalizeContractRow(r) {
  return {
    ...r,
    _kind: 'contract',
    _typeLabel: CONTRACT_SUBTYPE_LABELS[r.contract_subtype] || r.contract_subtype || 'Vertrag',
    _refNo: r.contract_number || r.project_number,
    _date: r.contract_date || r.created_at,
    _name: r.contract_name,
  }
}

function normalizeOrderRow(r) {
  return {
    ...r,
    _kind: 'order',
    _typeLabel: 'Bestellung',
    _refNo: r.order_number || r.project_number,
    _date: r.order_date || r.created_at,
    _name: null,
  }
}

// Filter chips component
function FilterChips({ label, options, active, onToggle, onClear }) {
  if (options.length === 0) return null
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <span className="text-xs text-text-muted">{label}:</span>
      <button
        type="button"
        onClick={onClear}
        className={`rounded-full border px-3 py-0.5 text-xs transition ${
          !active
            ? 'border-accent bg-accent text-white'
            : 'border-border text-text-muted hover:border-accent hover:text-accent'
        }`}
      >
        Alle
      </button>
      {options.map(({ value, label: lbl }) => (
        <button
          key={value}
          type="button"
          onClick={() => onToggle(value)}
          className={`rounded-full border px-3 py-0.5 text-xs transition ${
            active === value
              ? 'border-accent bg-accent text-white'
              : 'border-border text-text-muted hover:border-accent hover:text-accent'
          }`}
        >
          {lbl}
        </button>
      ))}
    </div>
  )
}

export function DocumentsContractsPage() {
  const [activeKind, setActiveKind] = useState('')      // '' | 'contract' | 'order'
  const [activeSubtype, setActiveSubtype] = useState('')
  const [activeSenderType, setActiveSenderType] = useState('')
  const [q, setQ] = useState('')
  const [expandedId, setExpandedId] = useState(null)

  const contractsQuery = useQuery({
    queryKey: ['documents-contracts-list'],
    queryFn: () => contractsApi.list({ limit: 500 }),
    staleTime: 30_000,
  })

  const ordersQuery = useQuery({
    queryKey: ['documents-orders-list'],
    queryFn: () => ordersApi.list({ limit: 500 }),
    staleTime: 30_000,
  })

  const isLoading = contractsQuery.isLoading || ordersQuery.isLoading
  const isError = contractsQuery.isError || ordersQuery.isError

  const allRows = useMemo(() => {
    const contracts = (contractsQuery.data || []).map(normalizeContractRow)
    const orders = (ordersQuery.data || []).map(normalizeOrderRow)
    return [...contracts, ...orders].sort(
      (a, b) => new Date(b.created_at || 0) - new Date(a.created_at || 0),
    )
  }, [contractsQuery.data, ordersQuery.data])

  const subtypesPresent = useMemo(() => {
    const seen = new Map()
    for (const r of allRows) {
      if (r._kind === 'contract' && r.contract_subtype) {
        seen.set(r.contract_subtype, CONTRACT_SUBTYPE_LABELS[r.contract_subtype] || r.contract_subtype)
      }
    }
    return [...seen.entries()].map(([value, label]) => ({ value, label })).sort((a, b) => a.label.localeCompare(b.label))
  }, [allRows])

  const senderTypesPresent = useMemo(() => {
    const seen = new Map()
    for (const r of allRows) {
      if (r.sender_type) {
        seen.set(r.sender_type, SENDER_TYPE_LABELS[r.sender_type] || r.sender_type)
      }
    }
    return [...seen.entries()].map(([value, label]) => ({ value, label })).sort((a, b) => a.label.localeCompare(b.label))
  }, [allRows])

  const filtered = useMemo(() => {
    const qLow = q.trim().toLowerCase()
    return allRows.filter((r) => {
      if (activeKind && r._kind !== activeKind) return false
      if (activeSubtype && r.contract_subtype !== activeSubtype) return false
      if (activeSenderType && r.sender_type !== activeSenderType) return false
      if (qLow) {
        const hay = [
          r.original_filename,
          r._name,
          r._refNo,
          r.sender_type,
          r._typeLabel,
        ]
          .filter(Boolean)
          .join(' ')
          .toLowerCase()
        if (!hay.includes(qLow)) return false
      }
      return true
    })
  }, [allRows, activeKind, activeSubtype, activeSenderType, q])

  const contractFileBlobLoader = useCallback((id) => contractsApi.getFile(id), [])
  const orderFileBlobLoader = useCallback((id) => ordersApi.getFile(id), [])

  function fileBlobLoaderForRow(row) {
    return row._kind === 'order' ? orderFileBlobLoader : contractFileBlobLoader
  }

  function toggleExpand(id) {
    setExpandedId((prev) => (prev === id ? null : id))
  }

  if (isError) {
    return (
      <div className="p-6 text-sm text-error">
        Fehler beim Laden: {contractsQuery.error?.message || ordersQuery.error?.message || 'unbekannt'}
      </div>
    )
  }

  return (
    <div className="flex flex-col gap-4 p-6">
      <div className="flex items-center justify-between">
        <h1 className="text-lg font-semibold">Verträge &amp; Bestellungen</h1>
        <span className="text-xs text-text-muted">{filtered.length} Einträge</span>
      </div>

      {/* Search */}
      <input
        type="text"
        placeholder="Suchen…"
        value={q}
        onChange={(e) => setQ(e.target.value)}
        className="w-full max-w-sm rounded border border-border bg-bg-input px-3 py-1.5 text-sm focus:outline-none focus:ring-1 focus:ring-accent"
      />

      {/* Kind filter */}
      <FilterChips
        label="Art"
        options={[
          { value: 'contract', label: 'Verträge' },
          { value: 'order', label: 'Bestellungen' },
        ]}
        active={activeKind}
        onToggle={(v) => setActiveKind((prev) => (prev === v ? '' : v))}
        onClear={() => setActiveKind('')}
      />

      {/* Subtype filter chips */}
      {subtypesPresent.length > 0 && (
        <FilterChips
          label="Typ"
          options={subtypesPresent}
          active={activeSubtype}
          onToggle={(v) => setActiveSubtype((prev) => (prev === v ? '' : v))}
          onClear={() => setActiveSubtype('')}
        />
      )}

      {/* Sender type filter chips */}
      {senderTypesPresent.length > 1 && (
        <FilterChips
          label="Partei"
          options={senderTypesPresent}
          active={activeSenderType}
          onToggle={(v) => setActiveSenderType((prev) => (prev === v ? '' : v))}
          onClear={() => setActiveSenderType('')}
        />
      )}

      {isLoading && (
        <div className="py-8 text-center text-sm text-text-muted">Lade…</div>
      )}

      {!isLoading && filtered.length === 0 && (
        <div className="rounded border border-border py-12 text-center text-sm text-text-muted">
          Keine Einträge gefunden.
        </div>
      )}

      {filtered.length > 0 && (
        <div className="overflow-x-auto rounded border border-border">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border bg-bg-subtle text-xs text-text-muted">
                <th className="px-3 py-2 text-left font-medium">Art / Typ</th>
                <th className="px-3 py-2 text-left font-medium">Datei</th>
                <th className="px-3 py-2 text-left font-medium">Nr. / Projekt</th>
                <th className="px-3 py-2 text-left font-medium">Datum</th>
                <th className="px-3 py-2 text-left font-medium">Partei</th>
                <th className="px-3 py-2 text-left font-medium">Datei</th>
                <th className="px-3 py-2 text-left font-medium">Sharepoint</th>
                <th className="px-3 py-2 text-left font-medium">Aktionen</th>
              </tr>
            </thead>
            <tbody>
              {filtered.map((row) => (
                <>
                  <tr
                    key={row.id}
                    className="border-b border-border transition hover:bg-bg-hover"
                  >
                    <td className="px-3 py-2">
                      <span
                        className={`rounded px-2 py-0.5 text-xs ${
                          row._kind === 'order'
                            ? 'bg-blue-500/10 text-blue-600'
                            : 'bg-accent/10 text-accent'
                        }`}
                      >
                        {row._typeLabel}
                      </span>
                    </td>
                    <td className="max-w-[220px] px-3 py-2">
                      <span className="block truncate text-xs" title={row.original_filename}>
                        {clip(row.original_filename || row.new_filename, 48)}
                      </span>
                      {row._name && (
                        <span className="block truncate text-[11px] text-text-muted" title={row._name}>
                          {clip(row._name, 44)}
                        </span>
                      )}
                    </td>
                    <td className="px-3 py-2 text-xs text-text-muted">
                      {row._refNo || '—'}
                    </td>
                    <td className="px-3 py-2 text-xs text-text-muted">
                      {formatDate(row._date)}
                    </td>
                    <td className="px-3 py-2 text-xs text-text-muted">
                      {SENDER_TYPE_LABELS[row.sender_type] || row.sender_type || '—'}
                    </td>
                    <td className="px-3 py-2">{fileStatusBadge(row)}</td>
                    <td className="px-3 py-2">{sharepointBadge(row)}</td>
                    <td className="px-3 py-2">
                      {row.file_exists && (
                        <button
                          type="button"
                          onClick={() => toggleExpand(row.id)}
                          className="rounded border border-border px-2 py-0.5 text-xs text-text-muted transition hover:border-accent hover:text-accent"
                        >
                          {expandedId === row.id ? 'Schließen' : 'Anzeigen'}
                        </button>
                      )}
                    </td>
                  </tr>
                  {expandedId === row.id && (
                    <tr key={`${row.id}-viewer`} className="border-b border-border bg-bg-subtle">
                      <td colSpan={8} className="px-4 py-3">
                        <DocumentViewSwitcher
                          doc={{
                            id: row.id,
                            original_filename: row.original_filename,
                            new_filename: row.new_filename,
                          }}
                          fileBlobLoader={fileBlobLoaderForRow(row)}
                          minContentHeight={480}
                        />
                      </td>
                    </tr>
                  )}
                </>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
