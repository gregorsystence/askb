import { useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { suppliersApi } from '../lib/api'

function emptyForm() {
  return {
    name: '',
    first_name: '',
    category: '',
    email: '',
    phone: '',
    street: '',
    house_number: '',
    postal_code: '',
    city: '',
    country: 'Deutschland',
    tax_id: '',
    status: 'active',
    notes: '',
  }
}

function PencilIcon() {
  return (
    <svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true">
      <path
        d="M3 17.25V21h3.75L19.81 7.94l-3.75-3.75L3 17.25zm18-11.5a1 1 0 0 0 0-1.41l-1.34-1.34a1 1 0 0 0-1.41 0l-1.05 1.05 3.75 3.75L21 5.75z"
        fill="currentColor"
      />
    </svg>
  )
}

export function SuppliersPage() {
  const qc = useQueryClient()
  const [q, setQ] = useState('')
  const [sort, setSort] = useState('name_asc')
  const [selectedId, setSelectedId] = useState(null)
  const [form, setForm] = useState(emptyForm)
  const [notice, setNotice] = useState('')

  const suppliersQuery = useQuery({
    queryKey: ['suppliers', q, sort],
    queryFn: () => suppliersApi.list({ q, sort }),
  })
  const rows = suppliersQuery.data || []
  const selected = useMemo(
    () => rows.find((row) => String(row.id) === String(selectedId)) || null,
    [rows, selectedId],
  )

  const createMutation = useMutation({
    mutationFn: (payload) => suppliersApi.create(payload),
    onSuccess: () => {
      setNotice('Lieferant angelegt.')
      setForm(emptyForm())
      qc.invalidateQueries({ queryKey: ['suppliers'] })
    },
    onError: (err) => setNotice(`Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`),
  })

  const updateMutation = useMutation({
    mutationFn: ({ id, payload }) => suppliersApi.update(id, payload),
    onSuccess: () => {
      setNotice('Lieferant gespeichert.')
      qc.invalidateQueries({ queryKey: ['suppliers'] })
    },
    onError: (err) => setNotice(`Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`),
  })

  return (
    <div className="flex flex-col gap-6">
      <header>
        <p className="text-xs uppercase tracking-[0.32em] text-text-muted">Lieferanten</p>
        <h1 className="mt-2 font-display text-3xl tracking-[0.16em] uppercase">Lieferantenliste</h1>
        <p className="mt-2 text-sm text-text-muted">
          Filterbare Lieferantenkarten mit strukturierten Stammdaten analog Subunternehmer-Basis.
        </p>
      </header>

      <section className="askb-card p-5">
        <p className="text-xs uppercase tracking-[0.24em] text-text-muted">Filter</p>
        <div className="mt-3 grid gap-3 md:grid-cols-3">
          <input
            className="askb-input"
            placeholder="Nach Name/Firma filtern..."
            value={q}
            onChange={(event) => setQ(event.target.value)}
          />
          <select className="askb-input" value={sort} onChange={(event) => setSort(event.target.value)}>
            <option value="name_asc">Sortierung: Name A-Z</option>
            <option value="name_desc">Sortierung: Name Z-A</option>
            <option value="created_desc">Sortierung: Neueste zuerst</option>
          </select>
          <button
            type="button"
            className="rounded border border-border-glow/60 px-3 py-2 text-xs uppercase tracking-[0.18em] text-text-muted hover:text-text-primary"
            onClick={() => {
              setSelectedId(null)
              setForm(emptyForm())
            }}
          >
            Neuer Lieferant
          </button>
        </div>
      </section>

      <section className="askb-card p-5">
        <p className="text-xs uppercase tracking-[0.24em] text-text-muted">Adressboxen ({rows.length})</p>
        <div className="mt-3 grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {rows.map((row) => (
            <article
              key={row.id}
              className={`rounded border p-4 ${String(selectedId) === String(row.id) ? 'border-accent-soft/60 bg-accent-soft/10' : 'border-border-glow/50 bg-bg-base/30'}`}
            >
              <div className="flex items-start justify-between gap-3">
                <div>
                  <p className="text-xs uppercase tracking-[0.2em] text-text-muted">Firma</p>
                  <h2 className="mt-1 text-sm text-text-primary">{row.name}</h2>
                </div>
                <button
                  type="button"
                  className="rounded border border-border-glow/60 p-1 text-text-muted hover:text-text-primary"
                  onClick={() => {
                    setSelectedId(row.id)
                    setForm({
                      name: row.name || '',
                      first_name: row.first_name || '',
                      category: row.category || '',
                      email: row.email || '',
                      phone: row.phone || '',
                      street: row.street || '',
                      house_number: row.house_number || '',
                      postal_code: row.postal_code || '',
                      city: row.city || '',
                      country: row.country || 'Deutschland',
                      tax_id: row.tax_id || '',
                      status: row.status || 'active',
                      notes: row.notes || '',
                    })
                  }}
                  aria-label={`Lieferant ${row.name} bearbeiten`}
                >
                  <PencilIcon />
                </button>
              </div>
              <div className="mt-3 space-y-1 text-xs text-text-muted">
                <p>Kategorie: {row.category || '—'}</p>
                <p>Ansprechpartner: {[row.first_name, row.name].filter(Boolean).join(' ') || row.name}</p>
                <p>E-Mail: {row.email || '—'}</p>
                <p>Telefon: {row.phone || '—'}</p>
                <p>NIP/USt-ID: {row.tax_id || '—'}</p>
                <p>Status: {row.status || '—'}</p>
                <p>{[row.street, row.house_number].filter(Boolean).join(' ') || '—'}</p>
                <p>{[row.postal_code, row.city].filter(Boolean).join(' ') || '—'}</p>
                <p>{row.country || '—'}</p>
                <p>
                  Notizen: <span className="text-text-primary">{row.notes?.trim() ? row.notes : '—'}</span>
                </p>
              </div>
            </article>
          ))}
          {!rows.length && <p className="text-sm text-text-muted">Keine Lieferanten gefunden.</p>}
        </div>
      </section>

      <section className="askb-card p-5">
        <p className="text-xs uppercase tracking-[0.24em] text-text-muted">
          {selected ? `Bearbeiten: ${selected.name}` : 'Neuen Lieferanten anlegen'}
        </p>
        <div className="mt-3 grid gap-3 sm:grid-cols-2">
          <FormInput label="Firma / Name" value={form.name} onChange={(value) => setForm((prev) => ({ ...prev, name: value }))} />
          <FormInput label="Vorname (Einzelunternehmer)" value={form.first_name} onChange={(value) => setForm((prev) => ({ ...prev, first_name: value }))} />
          <FormInput label="Kategorie" value={form.category} onChange={(value) => setForm((prev) => ({ ...prev, category: value }))} />
          <FormInput label="E-Mail" value={form.email} onChange={(value) => setForm((prev) => ({ ...prev, email: value }))} />
          <FormInput label="Telefon" value={form.phone} onChange={(value) => setForm((prev) => ({ ...prev, phone: value }))} />
          <FormInput label="Straße" value={form.street} onChange={(value) => setForm((prev) => ({ ...prev, street: value }))} />
          <FormInput label="Hausnummer" value={form.house_number} onChange={(value) => setForm((prev) => ({ ...prev, house_number: value }))} />
          <FormInput label="PLZ" value={form.postal_code} onChange={(value) => setForm((prev) => ({ ...prev, postal_code: value }))} />
          <FormInput label="Ort" value={form.city} onChange={(value) => setForm((prev) => ({ ...prev, city: value }))} />
          <FormInput label="Land" value={form.country} onChange={(value) => setForm((prev) => ({ ...prev, country: value }))} />
          <FormInput label="NIP / USt-ID" value={form.tax_id} onChange={(value) => setForm((prev) => ({ ...prev, tax_id: value }))} />
          <label className="flex flex-col gap-1">
            <span className="text-xs uppercase tracking-[0.18em] text-text-muted">Status</span>
            <select
              className="askb-input"
              value={form.status}
              onChange={(event) => setForm((prev) => ({ ...prev, status: event.target.value }))}
            >
              <option value="active">active</option>
              <option value="inactive">inactive</option>
              <option value="unconfirmed">unconfirmed</option>
            </select>
          </label>
          <label className="sm:col-span-2 flex flex-col gap-1">
            <span className="text-xs uppercase tracking-[0.18em] text-text-muted">Notizen / Quellen</span>
            <textarea
              className="askb-input min-h-[90px]"
              value={form.notes}
              onChange={(event) => setForm((prev) => ({ ...prev, notes: event.target.value }))}
            />
          </label>
        </div>
        <div className="mt-4 flex flex-wrap gap-2">
          <button
            type="button"
            className="askb-button-primary px-4 py-2 text-xs uppercase tracking-[0.18em]"
            disabled={!form.name.trim() || createMutation.isPending || updateMutation.isPending}
            onClick={() => {
              const payload = {
                ...form,
                name: form.name.trim(),
              }
              if (selected) {
                updateMutation.mutate({ id: selected.id, payload })
              } else {
                createMutation.mutate(payload)
              }
            }}
          >
            {selected ? 'Lieferant speichern' : 'Lieferant anlegen'}
          </button>
        </div>
        {notice && <p className="mt-3 text-xs text-text-muted">{notice}</p>}
      </section>
    </div>
  )
}

function FormInput({ label, value, onChange }) {
  return (
    <label className="flex flex-col gap-1">
      <span className="text-xs uppercase tracking-[0.18em] text-text-muted">{label}</span>
      <input className="askb-input" value={value} onChange={(event) => onChange(event.target.value)} />
    </label>
  )
}
