import { useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { customerContactsApi, customersApi } from '../lib/api'
import { EmailLink } from '../components/EmailLink'

function emptyForm() {
  return {
    customer_id: '',
    first_name: '',
    last_name: '',
    email: '',
    phone: '',
    position: '',
    notes: '',
    active: true,
  }
}

export function CustomerContactsPage() {
  const qc = useQueryClient()
  const [q, setQ] = useState('')
  const [form, setForm] = useState(emptyForm)
  const [selectedId, setSelectedId] = useState(null)
  const [notice, setNotice] = useState('')

  const customersQuery = useQuery({
    queryKey: ['customers-for-contacts'],
    queryFn: () => customersApi.list({}),
  })
  const contactsQuery = useQuery({
    queryKey: ['customer-contacts', q],
    queryFn: () => customerContactsApi.list({ q }),
  })
  const customers = customersQuery.data || []
  const contacts = contactsQuery.data || []

  const customerNameById = useMemo(() => {
    const m = new Map()
    for (const c of customers) m.set(String(c.id), c.company_name)
    return m
  }, [customers])

  const selected = useMemo(
    () => contacts.find((c) => String(c.id) === String(selectedId)) || null,
    [contacts, selectedId],
  )

  const createMutation = useMutation({
    mutationFn: (payload) => customerContactsApi.create(payload),
    onSuccess: () => {
      setNotice('Ansprechpartner angelegt.')
      setForm(emptyForm())
      qc.invalidateQueries({ queryKey: ['customer-contacts'] })
    },
    onError: (err) => setNotice(`Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`),
  })
  const updateMutation = useMutation({
    mutationFn: ({ id, payload }) => customerContactsApi.update(id, payload),
    onSuccess: () => {
      setNotice('Ansprechpartner gespeichert.')
      qc.invalidateQueries({ queryKey: ['customer-contacts'] })
    },
    onError: (err) => setNotice(`Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`),
  })

  return (
    <div className="flex flex-col gap-6">
      <header>
        <p className="text-xs uppercase tracking-[0.32em] text-text-muted">Kunden</p>
        <h1 className="mt-2 font-display text-3xl tracking-[0.16em] uppercase">
          Ansprechpartner
        </h1>
      </header>

      <section className="askb-card p-5">
        <label className="text-xs uppercase tracking-[0.18em] text-text-muted">Filter / Suche</label>
        <input
          className="askb-input mt-2"
          placeholder="Name, E-Mail, Position..."
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
      </section>

      <section className="askb-card p-5">
        <p className="text-xs uppercase tracking-[0.24em] text-text-muted">Kontaktboxen</p>
        <div className="mt-3 grid gap-3 md:grid-cols-2">
          {contacts.map((c) => (
            <button
              key={c.id}
              type="button"
              className={`rounded border p-3 text-left ${String(selectedId) === String(c.id) ? 'border-accent-soft/60 bg-accent-soft/10' : 'border-border-glow/50 bg-bg-base/40 hover:bg-bg-base/60'}`}
              onClick={() => {
                setSelectedId(c.id)
                setForm({
                  customer_id: String(c.customer_id || ''),
                  first_name: c.first_name || '',
                  last_name: c.last_name || '',
                  email: c.email || '',
                  phone: c.phone || '',
                  position: c.position || '',
                  notes: c.notes || '',
                  active: Boolean(c.active),
                })
              }}
            >
              <p className="text-sm text-text-primary">
                {(c.first_name || '')} {c.last_name}
              </p>
              <p className="text-xs text-text-muted">{customerNameById.get(String(c.customer_id)) || '—'}</p>
              <p className="mt-1 text-xs text-text-muted">
                <EmailLink email={c.email} className="text-xs" /> | {c.phone || '—'}
              </p>
              <p className="text-xs text-text-muted">{c.position || '—'}</p>
            </button>
          ))}
          {!contacts.length && (
            <p className="text-sm text-text-muted">Keine Ansprechpartner gefunden.</p>
          )}
        </div>
      </section>

      <section className="askb-card p-5">
        <p className="text-xs uppercase tracking-[0.24em] text-text-muted">
          {selected ? 'Ansprechpartner bearbeiten' : 'Neuen Ansprechpartner anlegen'}
        </p>
        <div className="mt-3 grid gap-3 sm:grid-cols-2">
          <label className="flex flex-col gap-1 sm:col-span-2">
            <span className="text-xs uppercase tracking-[0.18em] text-text-muted">Kunde</span>
            <select
              className="askb-input"
              value={form.customer_id}
              onChange={(e) => setForm((p) => ({ ...p, customer_id: e.target.value }))}
            >
              <option value="">- Kunde wählen -</option>
              {customers.map((c) => (
                <option key={c.id} value={c.id}>{c.company_name}</option>
              ))}
            </select>
          </label>
          <FormInput label="Vorname" value={form.first_name} onChange={(v) => setForm((p) => ({ ...p, first_name: v }))} />
          <FormInput label="Nachname" value={form.last_name} onChange={(v) => setForm((p) => ({ ...p, last_name: v }))} />
          <FormInput label="E-Mail" value={form.email} onChange={(v) => setForm((p) => ({ ...p, email: v }))} />
          <FormInput label="Telefon" value={form.phone} onChange={(v) => setForm((p) => ({ ...p, phone: v }))} />
          <FormInput label="Position" value={form.position} onChange={(v) => setForm((p) => ({ ...p, position: v }))} />
          <label className="flex items-center gap-2 text-sm text-text-primary">
            <input
              type="checkbox"
              checked={Boolean(form.active)}
              onChange={(e) => setForm((p) => ({ ...p, active: e.target.checked }))}
            />
            Aktiv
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
            disabled={!form.customer_id || !form.last_name.trim() || createMutation.isPending || updateMutation.isPending}
            onClick={() => {
              const payload = {
                ...form,
                customer_id: form.customer_id,
                last_name: form.last_name.trim(),
              }
              if (selected) {
                updateMutation.mutate({ id: selected.id, payload })
              } else {
                createMutation.mutate(payload)
              }
            }}
          >
            {selected ? 'Speichern' : 'Anlegen'}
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
        {notice && <p className="mt-3 text-xs text-text-muted">{notice}</p>}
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
