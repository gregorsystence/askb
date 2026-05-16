import { useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { customersApi } from '../lib/api'

function emptyForm() {
  return {
    company_name: '',
    street: '',
    house_number: '',
    postal_code: '',
    city: '',
    country: 'Deutschland',
    status: 'active',
    notes: '',
  }
}

export function CustomersPage() {
  const qc = useQueryClient()
  const [q, setQ] = useState('')
  const [selectedId, setSelectedId] = useState(null)
  const [form, setForm] = useState(emptyForm)
  const [notice, setNotice] = useState('')

  const customersQuery = useQuery({
    queryKey: ['customers', q],
    queryFn: () => customersApi.list({ q }),
  })
  const rows = customersQuery.data || []

  const selected = useMemo(
    () => rows.find((r) => String(r.id) === String(selectedId)) || null,
    [rows, selectedId],
  )

  const createMutation = useMutation({
    mutationFn: (payload) => customersApi.create(payload),
    onSuccess: () => {
      setNotice('Kunde angelegt.')
      setForm(emptyForm())
      qc.invalidateQueries({ queryKey: ['customers'] })
    },
    onError: (err) => setNotice(`Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`),
  })

  const updateMutation = useMutation({
    mutationFn: ({ id, payload }) => customersApi.update(id, payload),
    onSuccess: () => {
      setNotice('Kunde gespeichert.')
      qc.invalidateQueries({ queryKey: ['customers'] })
    },
    onError: (err) => setNotice(`Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`),
  })

  return (
    <div className="flex flex-col gap-6">
      <header>
        <p className="text-xs uppercase tracking-[0.32em] text-text-muted">Kunden</p>
        <h1 className="mt-2 font-display text-3xl tracking-[0.16em] uppercase">
          Firmenstammdaten
        </h1>
        <p className="mt-2 text-sm text-text-muted">
          Diese Liste enthält nur Firmendaten. Ansprechpartner werden separat gepflegt.
        </p>
      </header>

      <section className="askb-card p-5">
        <label className="text-xs uppercase tracking-[0.18em] text-text-muted">Suche</label>
        <input
          className="askb-input mt-2"
          placeholder="Firma suchen..."
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
      </section>

      <section className="askb-card p-5">
        <p className="text-xs uppercase tracking-[0.24em] text-text-muted">Kundenliste</p>
        <div className="mt-3 grid gap-2">
          {rows.map((row) => (
            <button
              key={row.id}
              type="button"
              className={`rounded border px-3 py-2 text-left text-sm ${String(selectedId) === String(row.id) ? 'border-accent-soft/60 bg-accent-soft/10 text-text-primary' : 'border-border-glow/50 text-text-muted hover:bg-bg-base/40'}`}
              onClick={() => {
                setSelectedId(row.id)
                setForm({
                  company_name: row.company_name || '',
                  street: row.street || '',
                  house_number: row.house_number || '',
                  postal_code: row.postal_code || '',
                  city: row.city || '',
                  country: row.country || 'Deutschland',
                  status: row.status || 'active',
                  notes: row.notes || '',
                })
              }}
            >
              {row.company_name} — {row.postal_code || '—'} {row.city || '—'}
            </button>
          ))}
          {!rows.length && (
            <p className="text-sm text-text-muted">Keine Kunden gefunden.</p>
          )}
        </div>
      </section>

      <section className="askb-card p-5">
        <p className="text-xs uppercase tracking-[0.24em] text-text-muted">
          {selected ? `Bearbeiten: ${selected.company_name}` : 'Neuen Kunden anlegen'}
        </p>
        <div className="mt-3 grid gap-3 sm:grid-cols-2">
          <FormInput label="Firmenname" value={form.company_name} onChange={(v) => setForm((p) => ({ ...p, company_name: v }))} />
          <FormInput label="Land" value={form.country} onChange={(v) => setForm((p) => ({ ...p, country: v || 'Deutschland' }))} />
          <FormInput label="Straße" value={form.street} onChange={(v) => setForm((p) => ({ ...p, street: v }))} />
          <FormInput label="Hausnummer" value={form.house_number} onChange={(v) => setForm((p) => ({ ...p, house_number: v }))} />
          <FormInput label="Postleitzahl" value={form.postal_code} onChange={(v) => setForm((p) => ({ ...p, postal_code: v }))} />
          <FormInput label="Ort" value={form.city} onChange={(v) => setForm((p) => ({ ...p, city: v }))} />
          <label className="flex flex-col gap-1">
            <span className="text-xs uppercase tracking-[0.18em] text-text-muted">Status</span>
            <select
              className="askb-input"
              value={form.status}
              onChange={(e) => setForm((p) => ({ ...p, status: e.target.value }))}
            >
              <option value="active">active</option>
              <option value="inactive">inactive</option>
              <option value="unconfirmed">unconfirmed</option>
            </select>
          </label>
          <label className="sm:col-span-2 flex flex-col gap-1">
            <span className="text-xs uppercase tracking-[0.18em] text-text-muted">Notizen</span>
            <textarea
              className="askb-input min-h-[90px]"
              value={form.notes}
              onChange={(e) => setForm((p) => ({ ...p, notes: e.target.value }))}
            />
          </label>
        </div>
        <div className="mt-4 flex flex-wrap gap-2">
          <button
            type="button"
            className="askb-button-primary px-4 py-2 text-xs uppercase tracking-[0.18em]"
            disabled={!form.company_name.trim() || createMutation.isPending || updateMutation.isPending}
            onClick={() => {
              const payload = {
                ...form,
                country: form.country || 'Deutschland',
                company_name: form.company_name.trim(),
              }
              if (selected) {
                updateMutation.mutate({ id: selected.id, payload })
              } else {
                createMutation.mutate(payload)
              }
            }}
          >
            {selected ? 'Kunde speichern' : 'Kunde anlegen'}
          </button>
          {selected && (
            <button
              type="button"
              className="rounded border border-border-glow/60 px-3 py-2 text-xs uppercase tracking-[0.18em] text-text-muted hover:border-accent-soft/60 hover:text-text-primary"
              onClick={() => {
                setSelectedId(null)
                setForm(emptyForm())
              }}
            >
              Neu statt Bearbeiten
            </button>
          )}
        </div>
        {notice && (
          <p className="mt-3 text-xs text-text-muted">{notice}</p>
        )}
      </section>
    </div>
  )
}

function FormInput({ label, value, onChange }) {
  return (
    <label className="flex flex-col gap-1">
      <span className="text-xs uppercase tracking-[0.18em] text-text-muted">{label}</span>
      <input className="askb-input" value={value} onChange={(e) => onChange(e.target.value)} />
    </label>
  )
}
