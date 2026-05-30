import { Fragment, useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { BankingAccountModal } from '../components/banking/BankingAccountModal'
import {
  buildBankModalInitialValues,
  PaymentCommittedBankCell,
} from '../components/payments/PaymentCommittedBankCell'
import { PaymentSearchSelect } from '../components/payments/PaymentSearchSelect'
import { contractorsApi, customersApi, finanzenApi, mandantsApi, suppliersApi } from '../lib/api'
import { formatEuroDE } from '../lib/currencyFormat'
import { shortHouseBankLabel } from '../lib/paymentBankDisplay'
import { entityOptionsForKind, PAYMENT_ENTITY_KIND_FILTER_OPTIONS } from '../lib/paymentEntityOptions'
import { resolvePaymentParties } from '../lib/paymentPartyDisplay'

function counterpartyColumnLabel(direction) {
  const d = String(direction || '').trim().toLowerCase()
  if (d === 'inbound' || d === 'incoming' || d === 'eingang') return 'Absender'
  if (d === 'outbound' || d === 'outgoing' || d === 'ausgang') return 'Empfänger'
  return 'Gegenkonto'
}

function directionLabel(direction) {
  const d = String(direction || '').trim().toLowerCase()
  if (d === 'inbound' || d === 'incoming' || d === 'eingang') return 'Eingang'
  if (d === 'outbound' || d === 'outgoing' || d === 'ausgang') return 'Ausgang'
  return direction || '—'
}

function clipText(value, max = 48) {
  const text = String(value || '').trim()
  if (!text) return '—'
  return text.length > max ? `${text.slice(0, max)}…` : text
}

export function ZahlungenPage() {
  const qc = useQueryClient()
  const [expandedId, setExpandedId] = useState(null)
  const [bankModalRow, setBankModalRow] = useState(null)
  const [entityListsRequested, setEntityListsRequested] = useState(false)
  const [filters, setFilters] = useState({
    date_from: '',
    date_to: '',
    entity_kind: '',
    entity_id: '',
    direction: '',
    matching_status: '',
    page: 1,
  })
  const [notice, setNotice] = useState('')

  const query = useQuery({
    queryKey: ['finanzen-payments', filters],
    queryFn: () => finanzenApi.payments.list({
      date_from: filters.date_from || undefined,
      date_to: filters.date_to || undefined,
      entity_kind: filters.entity_kind || undefined,
      entity_id: filters.entity_id || undefined,
      direction: filters.direction || undefined,
      matching_status: filters.matching_status || undefined,
      page: filters.page,
    }),
  })

  const contractorsQuery = useQuery({
    queryKey: ['contractors-for-zahlungen-filter'],
    queryFn: () => contractorsApi.list(),
    enabled: entityListsRequested && filters.entity_kind === 'subunternehmer',
    staleTime: 300_000,
  })
  const suppliersQuery = useQuery({
    queryKey: ['suppliers-for-zahlungen-filter'],
    queryFn: () => suppliersApi.list(),
    enabled: entityListsRequested && filters.entity_kind === 'lieferant',
    staleTime: 300_000,
  })
  const customersQuery = useQuery({
    queryKey: ['customers-for-zahlungen-filter'],
    queryFn: () => customersApi.list(),
    enabled: entityListsRequested && filters.entity_kind === 'kunde',
    staleTime: 300_000,
  })
  const mandantsQuery = useQuery({
    queryKey: ['mandants-for-zahlungen-filter'],
    queryFn: () => mandantsApi.list(),
    enabled: entityListsRequested && filters.entity_kind === 'mandant',
    staleTime: 300_000,
  })

  const entityFilterOptions = useMemo(
    () => entityOptionsForKind(filters.entity_kind, {
      contractors: contractorsQuery.data || [],
      suppliers: suppliersQuery.data || [],
      customers: customersQuery.data || [],
      mandants: mandantsQuery.data || [],
    }),
    [filters.entity_kind, contractorsQuery.data, suppliersQuery.data, customersQuery.data, mandantsQuery.data],
  )

  const deleteMutation = useMutation({
    mutationFn: (paymentId) => finanzenApi.payments.deleteCommitted(paymentId),
    onSuccess: (data) => {
      qc.invalidateQueries({ queryKey: ['finanzen-payments'] })
      qc.invalidateQueries({ queryKey: ['payments-queue-stats'] })
      setExpandedId(null)
      setNotice(
        data?.restored_stage_item_id
          ? 'Zahlung gelöscht — Stage-Zeile wiederhergestellt (staged, erneut commitbar im Import-Wizard).'
          : 'Zahlung gelöscht — Queue auf pending gesetzt (neuer Run nötig).',
      )
    },
    onError: (err) => setNotice(err?.response?.data?.detail || err?.message || 'Löschen fehlgeschlagen'),
  })

  const items = query.data?.items || []

  return (
    <div className="flex flex-col gap-6">
      <header>
        <p className="text-xs uppercase tracking-[0.32em] text-text-muted">Finanzen / Steuer</p>
        <h1 className="mt-2 font-display text-3xl tracking-[0.16em] uppercase">Zahlungen</h1>
        <p className="mt-2 text-sm text-text-muted">
          Gelöschte Zahlungen erscheinen wieder als staged im Payments-Import (gleicher Run) und sind erneut commitbar.
        </p>
      </header>

      {notice && <p className="text-xs text-text-muted">{notice}</p>}

      <div className="askb-card grid grid-cols-1 gap-3 p-4 md:grid-cols-3 lg:grid-cols-6">
        <label className="text-xs uppercase tracking-[0.16em] text-text-muted">
          Von
          <input type="date" className="mt-1 block w-full rounded border border-border-glow bg-bg-elev px-2 py-1.5 text-sm" value={filters.date_from} onChange={(e) => setFilters((f) => ({ ...f, date_from: e.target.value, page: 1 }))} />
        </label>
        <label className="text-xs uppercase tracking-[0.16em] text-text-muted">
          Bis
          <input type="date" className="mt-1 block w-full rounded border border-border-glow bg-bg-elev px-2 py-1.5 text-sm" value={filters.date_to} onChange={(e) => setFilters((f) => ({ ...f, date_to: e.target.value, page: 1 }))} />
        </label>
        <label className="text-xs uppercase tracking-[0.16em] text-text-muted">
          Entitätstyp
          <select
            className="mt-1 block w-full rounded border border-border-glow bg-bg-elev px-2 py-1.5 text-sm"
            value={filters.entity_kind}
            onChange={(e) => setFilters((f) => ({ ...f, entity_kind: e.target.value, entity_id: '', page: 1 }))}
          >
            {PAYMENT_ENTITY_KIND_FILTER_OPTIONS.map((opt) => (
              <option key={opt.value || 'all'} value={opt.value}>{opt.label}</option>
            ))}
          </select>
        </label>
        {filters.entity_kind ? (
          <label className="text-xs uppercase tracking-[0.16em] text-text-muted md:col-span-2">
            Entität (Firma / Name)
            <div className="mt-1" onFocus={() => setEntityListsRequested(true)}>
              <PaymentSearchSelect
                options={entityFilterOptions}
                value={filters.entity_id}
                placeholder="Entität suchen (Firma, Name)…"
                onChange={(entityId) => setFilters((f) => ({ ...f, entity_id: entityId || '', page: 1 }))}
              />
            </div>
          </label>
        ) : (
          <div className="hidden lg:block" aria-hidden="true" />
        )}
        <label className="text-xs uppercase tracking-[0.16em] text-text-muted">
          Richtung
          <select className="mt-1 block w-full rounded border border-border-glow bg-bg-elev px-2 py-1.5 text-sm" value={filters.direction} onChange={(e) => setFilters((f) => ({ ...f, direction: e.target.value, page: 1 }))}>
            <option value="">Alle</option>
            <option value="inbound">Eingang</option>
            <option value="outbound">Ausgang</option>
          </select>
        </label>
        <label className="text-xs uppercase tracking-[0.16em] text-text-muted">
          Matching
          <select className="mt-1 block w-full rounded border border-border-glow bg-bg-elev px-2 py-1.5 text-sm" value={filters.matching_status} onChange={(e) => setFilters((f) => ({ ...f, matching_status: e.target.value, page: 1 }))}>
            <option value="">Alle</option>
            <option value="matched">Matched</option>
            <option value="needs_review">Review</option>
            <option value="unmatched">Unmatched</option>
          </select>
        </label>
      </div>

      <div className="askb-card overflow-x-auto p-4">
        <table className="min-w-full text-xs">
          <thead>
            <tr className="text-left text-[10px] uppercase tracking-[0.16em] text-text-muted">
              <th className="py-2 pr-3">Datum</th>
              <th className="py-2 pr-3">Betrag</th>
              <th className="py-2 pr-3">Richtung</th>
              <th className="py-2 pr-3">Gegenkonto</th>
              <th className="py-2 pr-3">Verwendungszweck</th>
              <th className="py-2 pr-3">Gegenkonto-Bank</th>
              <th className="py-2 pr-3">Hauskonto</th>
              <th className="py-2 pr-3">Status</th>
            </tr>
          </thead>
          <tbody>
            {items.map((row) => {
              const expanded = expandedId === row.id
              const parties = resolvePaymentParties(row)
              const remoteParty = row.direction === 'inbound' ? parties.sender : parties.receiver
              const gegenkontoName = row.entity_label || remoteParty || row.counterparty_name
              const remoteLabel = counterpartyColumnLabel(row.direction)
              return (
                <Fragment key={row.id}>
                  <tr
                    className={`cursor-pointer border-t border-border-glow/40 align-top ${expanded ? 'bg-accent/10' : 'hover:bg-bg-base/20'}`}
                    onClick={() => setExpandedId((prev) => (prev === row.id ? null : row.id))}
                  >
                    <td className="py-2 pr-3">{row.booking_date || '—'}</td>
                    <td className="py-2 pr-3">{row.amount != null ? formatEuroDE(row.amount) : '—'}</td>
                    <td className="py-2 pr-3">{directionLabel(row.direction)}</td>
                    <td className="py-2 pr-3" title={remoteLabel}>
                      <p className="text-text-primary">{clipText(gegenkontoName, 40)}</p>
                    </td>
                    <td className="py-2 pr-3" title={row.purpose || ''}>
                      <p className="text-text-primary leading-snug">{clipText(row.purpose, 56)}</p>
                    </td>
                    <td className="py-2 pr-3">
                      <PaymentCommittedBankCell
                        row={row}
                        onAddBank={setBankModalRow}
                      />
                    </td>
                    <td className="py-2 pr-3">
                      <p className="text-text-primary">{shortHouseBankLabel(row)}</p>
                    </td>
                    <td className="py-2 pr-3">{row.matching_status}</td>
                  </tr>
                  {expanded && (
                    <tr className="border-b border-border-glow/20 bg-bg-base/20">
                      <td colSpan={8} className="px-3 py-3">
                        <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-3">
                          <div>
                            <p className="text-[10px] uppercase tracking-wider text-text-muted">Verwendungszweck (vollständig)</p>
                            <p className="mt-1 text-xs text-text-primary">{row.purpose || '—'}</p>
                          </div>
                          <div>
                            <p className="text-[10px] uppercase tracking-wider text-text-muted">Rechnungsreferenz</p>
                            <p className="mt-1 text-xs text-text-primary">{row.invoice_nr_extracted || '—'}</p>
                          </div>
                          <div>
                            <p className="text-[10px] uppercase tracking-wider text-text-muted">Buchungskonto</p>
                            <p className="mt-1 text-xs text-text-primary">{row.bb_posting_account || '—'}</p>
                          </div>
                          <div>
                            <p className="text-[10px] uppercase tracking-wider text-text-muted">Kontoinhaber</p>
                            <p className="mt-1 text-xs text-text-primary">{row.account_holder_name || row.counterparty_name || '—'}</p>
                          </div>
                          <div>
                            <p className="text-[10px] uppercase tracking-wider text-text-muted">IBAN / BIC</p>
                            <p className="mt-1 font-mono text-xs text-text-primary">
                              {[row.counterparty_iban, row.counterparty_bic].filter(Boolean).join(' · ') || '—'}
                            </p>
                          </div>
                          <div>
                            <p className="text-[10px] uppercase tracking-wider text-text-muted">Entität</p>
                            <p className="mt-1 text-xs text-text-primary">
                              {[row.entity_kind, row.entity_label].filter(Boolean).join(' · ') || '—'}
                            </p>
                          </div>
                        </div>
                        <div className="mt-4 flex justify-end">
                          <button
                            type="button"
                            className="rounded border border-danger/50 px-3 py-1.5 text-[10px] uppercase tracking-[0.14em] text-danger hover:bg-danger/10"
                            disabled={deleteMutation.isPending}
                            onClick={() => {
                              if (!window.confirm(`Zahlung ${row.counterparty_name || row.id} löschen und wieder commitbar machen?`)) return
                              deleteMutation.mutate(row.id)
                            }}
                          >
                            Löschen
                          </button>
                        </div>
                      </td>
                    </tr>
                  )}
                </Fragment>
              )
            })}
            {items.length === 0 && (
              <tr><td colSpan={8} className="py-4 text-text-muted">Keine Zahlungen gefunden.</td></tr>
            )}
          </tbody>
        </table>
        <div className="mt-4 flex items-center justify-between text-xs text-text-muted">
          <span>{query.data?.total ?? 0} Einträge</span>
          <div className="flex gap-2">
            <button type="button" disabled={filters.page <= 1} className="rounded border border-border-glow px-2 py-1 disabled:opacity-40" onClick={() => setFilters((f) => ({ ...f, page: f.page - 1 }))}>Zurück</button>
            <button type="button" disabled={(filters.page * 50) >= (query.data?.total || 0)} className="rounded border border-border-glow px-2 py-1 disabled:opacity-40" onClick={() => setFilters((f) => ({ ...f, page: f.page + 1 }))}>Weiter</button>
          </div>
        </div>
      </div>

      {bankModalRow && bankModalRow.entity_kind && bankModalRow.entity_id && (
        <BankingAccountModal
          ownerKind={bankModalRow.entity_kind}
          ownerId={bankModalRow.entity_id}
          initialValues={buildBankModalInitialValues(bankModalRow)}
          onClose={() => setBankModalRow(null)}
          onSaved={() => {
            qc.invalidateQueries({ queryKey: ['finanzen-payments'] })
            setBankModalRow(null)
          }}
        />
      )}
    </div>
  )
}
