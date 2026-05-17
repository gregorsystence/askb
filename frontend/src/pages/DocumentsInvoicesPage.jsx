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
  const [columnFilters, setColumnFilters] = useState({
    invoice_nr: '',
    sender_company: '',
    recipient_company: '',
    invoice_date: '',
  })
  const [expandedId, setExpandedId] = useState(null)
  const [editingRow, setEditingRow] = useState(null)

  const invoicesQuery = useQuery({
    queryKey: ['documents-invoices-list', senderType, status],
    queryFn: () =>
      documentsApi.listInvoices({
        limit: 500,
        sender_type: senderType || undefined,
        classification_status: status || undefined,
      }),
  })

  const saveMutation = useMutation({
    mutationFn: ({ documentId, payload }) => documentsApi.upsertInvoice(documentId, payload),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['documents-invoices-list'] })
      setEditingRow(null)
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
        row.sender_company,
        row.sender_email,
        row.recipient_company,
      ]
        .map((v) => String(v || '').toLowerCase())
        .join(' ')
      return hay.includes(needle)
    })
  }, [invoicesQuery.data, q])

  const filteredRows = useMemo(() => {
    return rows.filter((row) => {
      if (
        columnFilters.invoice_nr &&
        !String(row.invoice_nr || '').toLowerCase().includes(columnFilters.invoice_nr.toLowerCase())
      ) {
        return false
      }
      if (
        columnFilters.sender_company &&
        !String(row.sender_company || '').toLowerCase().includes(columnFilters.sender_company.toLowerCase())
      ) {
        return false
      }
      if (
        columnFilters.recipient_company &&
        !String(row.recipient_company || '').toLowerCase().includes(columnFilters.recipient_company.toLowerCase())
      ) {
        return false
      }
      if (
        columnFilters.invoice_date &&
        !String(row.invoice_date || '').toLowerCase().includes(columnFilters.invoice_date.toLowerCase())
      ) {
        return false
      }
      return true
    })
  }, [rows, columnFilters])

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
        <div className="grid gap-3 md:grid-cols-3">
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
        </div>

        <div className="mt-3 text-xs text-text-muted">
          Treffer: <span className="text-text-primary">{filteredRows.length}</span> / Gesamt:{' '}
          <span className="text-text-primary">{(invoicesQuery.data || []).length}</span>
        </div>
      </section>

      <section className="askb-card p-5">
        <p className="text-xs uppercase tracking-[0.24em] text-text-muted">Rechnungsliste</p>
        {invoicesQuery.isLoading && <p className="mt-3 text-sm text-text-muted">Lade Rechnungen…</p>}
        {invoicesQuery.isError && (
          <p className="mt-3 text-sm text-danger">
            Fehler beim Laden: {readableError(invoicesQuery.error)}
          </p>
        )}
        {!invoicesQuery.isLoading && !invoicesQuery.isError && (
          <div className="mt-3 overflow-x-auto">
            <table className="min-w-[1300px] w-full text-xs">
              <thead>
                <tr className="text-left text-text-muted">
                  <th className="border-b border-border-glow px-2 py-2">Aktion</th>
                  <th className="border-b border-border-glow px-2 py-2">Rechnungsnr</th>
                  <th className="border-b border-border-glow px-2 py-2">Rechnungsdatum</th>
                  <th className="border-b border-border-glow px-2 py-2">Absender</th>
                  <th className="border-b border-border-glow px-2 py-2">Empfänger</th>
                  <th className="border-b border-border-glow px-2 py-2">Betrag</th>
                  <th className="border-b border-border-glow px-2 py-2">Netto</th>
                  <th className="border-b border-border-glow px-2 py-2">VAT</th>
                  <th className="border-b border-border-glow px-2 py-2">Tax-Exchange</th>
                  <th className="border-b border-border-glow px-2 py-2">Status</th>
                </tr>
                <tr className="text-left text-text-muted">
                  <th className="border-b border-border-glow px-2 py-1" />
                  <th className="border-b border-border-glow px-2 py-1">
                    <input
                      className="askb-input h-8"
                      value={columnFilters.invoice_nr}
                      onChange={(event) => setColumnFilters((prev) => ({ ...prev, invoice_nr: event.target.value }))}
                    />
                  </th>
                  <th className="border-b border-border-glow px-2 py-1">
                    <input
                      className="askb-input h-8"
                      value={columnFilters.invoice_date}
                      onChange={(event) => setColumnFilters((prev) => ({ ...prev, invoice_date: event.target.value }))}
                    />
                  </th>
                  <th className="border-b border-border-glow px-2 py-1">
                    <input
                      className="askb-input h-8"
                      value={columnFilters.sender_company}
                      onChange={(event) => setColumnFilters((prev) => ({ ...prev, sender_company: event.target.value }))}
                    />
                  </th>
                  <th className="border-b border-border-glow px-2 py-1">
                    <input
                      className="askb-input h-8"
                      value={columnFilters.recipient_company}
                      onChange={(event) => setColumnFilters((prev) => ({ ...prev, recipient_company: event.target.value }))}
                    />
                  </th>
                  <th className="border-b border-border-glow px-2 py-1" colSpan={5} />
                </tr>
              </thead>
              <tbody>
                {filteredRows.map((row) => (
                  <Fragment key={row.id}>
                    <tr key={row.id} className="border-b border-border-glow/40 align-top">
                      <td className="px-2 py-2">
                        <div className="flex gap-2">
                          <button
                            type="button"
                            className="rounded border border-border-glow/60 px-2 py-1 text-[10px] uppercase tracking-[0.12em] text-text-muted hover:text-text-primary"
                            onClick={() => setExpandedId((prev) => (prev === row.id ? null : row.id))}
                          >
                            {expandedId === row.id ? 'Zu' : 'Auf'}
                          </button>
                          <button
                            type="button"
                            className="rounded border border-border-glow/60 px-2 py-1 text-[10px] uppercase tracking-[0.12em] text-text-muted hover:text-text-primary"
                            onClick={() => setEditingRow({ ...row })}
                          >
                            Bearbeiten
                          </button>
                        </div>
                      </td>
                      <td className="px-2 py-2">{row.invoice_nr || '—'}</td>
                      <td className="px-2 py-2">{row.invoice_date || '—'}</td>
                      <td className="px-2 py-2">
                        <p className="text-text-primary">{clip(row.sender_company || row.sender_name, 36)}</p>
                        <p className="text-text-muted">{clip(row.sender_email, 34)}</p>
                        <p className="text-text-faint">{row.sender_type || '—'}</p>
                      </td>
                      <td className="px-2 py-2 text-text-muted">{clip(row.recipient_company || row.recipient_name, 46)}</td>
                      <td className="px-2 py-2 text-text-primary">{money(row.value_euro)}</td>
                      <td className="px-2 py-2 text-text-primary">{money(row.value_net_euro)}</td>
                      <td className="px-2 py-2 text-text-primary">{money(row.value_vat_euro)}</td>
                      <td className="px-2 py-2">{row.tax_exchange ? 'true' : 'false'}</td>
                      <td className="px-2 py-2">{row.classification_status || '—'}</td>
                    </tr>
                    {expandedId === row.id && (
                      <tr className="border-b border-border-glow/40 bg-bg-base/20">
                        <td className="px-2 py-3" colSpan={10}>
                          <div className="grid gap-3 xl:grid-cols-[55%_45%]">
                            <div className="overflow-hidden rounded border border-border-glow/50">
                              <iframe
                                title={`preview-${row.document_id}`}
                                src={documentsApi.fileUrl(row.document_id)}
                                className="h-[420px] w-full bg-white"
                              />
                            </div>
                            <div className="grid gap-2 text-xs text-text-muted md:grid-cols-2">
                              {INVOICE_FIELD_KEYS.map((key) => (
                                <div key={key} className="rounded border border-border-glow/40 p-2">
                                  <p className="text-[10px] uppercase tracking-[0.12em]">{key}</p>
                                  <p className="mt-1 text-text-primary">{String(row[key] ?? '—')}</p>
                                </div>
                              ))}
                            </div>
                          </div>
                        </td>
                      </tr>
                    )}
                  </Fragment>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
      {editingRow && (
        <section className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
          <div className="askb-card max-h-[90vh] w-full max-w-6xl overflow-y-auto p-5">
            <div className="flex items-center justify-between">
              <h2 className="font-display text-xl uppercase tracking-[0.14em]">Rechnungsformular</h2>
              <button type="button" className="askb-button-ghost px-3 py-2" onClick={() => setEditingRow(null)}>
                Schliessen
              </button>
            </div>
            <div className="mt-4 grid gap-3 md:grid-cols-3">
              {INVOICE_FIELD_KEYS.map((key) => (
                <label key={key} className="flex flex-col gap-1">
                  <span className="text-[10px] uppercase tracking-[0.12em] text-text-muted">{key}</span>
                  <input
                    className="askb-input"
                    value={editingRow[key] ?? ''}
                    onChange={(event) => setEditingRow((prev) => ({ ...prev, [key]: event.target.value }))}
                  />
                </label>
              ))}
            </div>
            <div className="mt-4">
              <button
                type="button"
                className="askb-button-primary px-4 py-2 text-xs uppercase tracking-[0.16em]"
                disabled={saveMutation.isPending}
                onClick={() => {
                  const payload = { ...editingRow, tax_exchange: String(editingRow.tax_exchange) === 'true' }
                  saveMutation.mutate({ documentId: editingRow.document_id, payload })
                }}
              >
                {saveMutation.isPending ? 'Speichern...' : 'Speichern'}
              </button>
            </div>
          </div>
        </section>
      )}
    </div>
  )
}

const INVOICE_FIELD_KEYS = [
  'sender_type',
  'sender_reference_id',
  'mandant_id',
  'mandant_contact_id',
  'invoice_type',
  'paid_status',
  'classification_status',
  'invoice_nr',
  'invoice_date',
  'value_euro',
  'value_net_euro',
  'value_vat_euro',
  'value_vat_percent',
  'value_gross_euro',
  'tax_exchange',
  'sender_name',
  'sender_firstname',
  'sender_company',
  'sender_street',
  'sender_hausnr',
  'sender_plz',
  'sender_city',
  'sender_country',
  'sender_email',
  'recipient_name',
  'recipient_firstname',
  'recipient_company',
  'recipient_street',
  'recipient_hausnr',
  'recipient_city',
  'recipient_plz',
  'recipient_country',
  'notes',
]

