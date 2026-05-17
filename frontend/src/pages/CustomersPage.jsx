import { useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { customerContactsApi, customersApi } from '../lib/api'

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
  const [customerEditId, setCustomerEditId] = useState(null)
  const [customerForm, setCustomerForm] = useState(emptyForm)
  const [contactCreateForm, setContactCreateForm] = useState({
    customer_id: '',
    first_name: '',
    last_name: '',
    email: '',
    phone: '',
    position: '',
    notes: '',
    active: true,
  })
  const [contactEditId, setContactEditId] = useState(null)
  const [contactEditForm, setContactEditForm] = useState(null)
  const [expandedContactForms, setExpandedContactForms] = useState({})
  const [notice, setNotice] = useState('')

  const customersQuery = useQuery({
    queryKey: ['customers'],
    queryFn: () => customersApi.list({}),
  })
  const contactsQuery = useQuery({
    queryKey: ['customer-contacts'],
    queryFn: () => customerContactsApi.list({}),
  })
  const rows = customersQuery.data || []
  const contacts = contactsQuery.data || []
  const filteredRows = useMemo(() => {
    const needle = q.trim().toLowerCase()
    if (!needle) return rows
    return rows.filter((row) => {
      const city = String(row.city || '').toLowerCase()
      const name = String(row.company_name || '').toLowerCase()
      const postal = String(row.postal_code || '').toLowerCase()
      return name.includes(needle) || city.includes(needle) || postal.includes(needle)
    })
  }, [rows, q])
  const contactsByCustomerId = useMemo(() => {
    const map = new Map()
    for (const contact of contacts) {
      const key = String(contact.customer_id || '')
      if (!map.has(key)) map.set(key, [])
      map.get(key).push(contact)
    }
    return map
  }, [contacts])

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
      setCustomerEditId(null)
      setCustomerForm(emptyForm())
    },
    onError: (err) => setNotice(`Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`),
  })
  const createContactMutation = useMutation({
    mutationFn: (payload) => customerContactsApi.create(payload),
    onSuccess: () => {
      setNotice('Ansprechpartner angelegt.')
      setContactCreateForm({
        customer_id: '',
        first_name: '',
        last_name: '',
        email: '',
        phone: '',
        position: '',
        notes: '',
        active: true,
      })
      qc.invalidateQueries({ queryKey: ['customer-contacts'] })
    },
    onError: (err) => setNotice(`Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`),
  })
  const updateContactMutation = useMutation({
    mutationFn: ({ id, payload }) => customerContactsApi.update(id, payload),
    onSuccess: () => {
      setNotice('Ansprechpartner gespeichert.')
      setContactEditId(null)
      setContactEditForm(null)
      qc.invalidateQueries({ queryKey: ['customer-contacts'] })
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
          placeholder="Firma, PLZ oder Ort suchen..."
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
      </section>

      {customersQuery.isError && (
        <section className="askb-card p-5">
          <p className="text-sm text-danger">
            Kunden konnten nicht geladen werden: {customersQuery.error?.response?.data?.detail || customersQuery.error?.message || 'unbekannt'}
          </p>
        </section>
      )}

      {!customersQuery.isError && (
        <section className="flex flex-col gap-4">
          {customersQuery.isLoading && (
            <div className="askb-card p-5 text-sm text-text-muted">Kunden werden geladen...</div>
          )}
          {!customersQuery.isLoading && !filteredRows.length && (
            <div className="askb-card p-5 text-sm text-text-muted">Kein Kunde gefunden.</div>
          )}

          {filteredRows.map((row) => {
            const customerContacts = contactsByCustomerId.get(String(row.id)) || []
            const isEditingCustomer = String(customerEditId) === String(row.id)
            return (
              <article key={row.id} className="askb-card w-full p-5">
                <div className="grid gap-4 xl:grid-cols-[25%_75%]">
                  <div className="border-l-2 border-accent-soft/60 pl-4 text-xs">
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <p className="text-[10px] uppercase tracking-[0.18em] text-text-muted">Kunde</p>
                        <h2 className="mt-1 text-sm text-text-primary">{row.company_name}</h2>
                      </div>
                      <button
                        type="button"
                        className="rounded border border-border-glow/60 px-2 py-1 text-[10px] text-text-muted hover:text-text-primary"
                        onClick={() => {
                          setCustomerEditId(row.id)
                          setCustomerForm({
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
                        Stift
                      </button>
                    </div>
                    <div className="mt-3 space-y-1 text-text-muted">
                      <p>{[row.street, row.house_number].filter(Boolean).join(' ') || '—'}</p>
                      <p>{[row.postal_code, row.city].filter(Boolean).join(' ') || '—'}</p>
                      <p>{row.country || '—'}</p>
                      <p>Status: {row.status || '—'}</p>
                      <p>Notizen: {row.notes || '—'}</p>
                    </div>
                    {isEditingCustomer && (
                      <div className="mt-3 space-y-2">
                        <FormInput label="Firmenname" value={customerForm.company_name} onChange={(v) => setCustomerForm((p) => ({ ...p, company_name: v }))} />
                        <FormInput label="Straße" value={customerForm.street} onChange={(v) => setCustomerForm((p) => ({ ...p, street: v }))} />
                        <FormInput label="Hausnummer" value={customerForm.house_number} onChange={(v) => setCustomerForm((p) => ({ ...p, house_number: v }))} />
                        <FormInput label="Postleitzahl" value={customerForm.postal_code} onChange={(v) => setCustomerForm((p) => ({ ...p, postal_code: v }))} />
                        <FormInput label="Ort" value={customerForm.city} onChange={(v) => setCustomerForm((p) => ({ ...p, city: v }))} />
                        <button
                          type="button"
                          className="askb-button-primary w-full px-3 py-2 text-[10px] uppercase tracking-[0.16em]"
                          onClick={() => {
                            updateMutation.mutate({
                              id: row.id,
                              payload: {
                                ...customerForm,
                                company_name: customerForm.company_name.trim(),
                                country: customerForm.country || 'Deutschland',
                              },
                            })
                          }}
                          disabled={!customerForm.company_name.trim() || updateMutation.isPending}
                        >
                          Kundendaten speichern
                        </button>
                      </div>
                    )}
                  </div>

                  <div>
                    <p className="text-[10px] uppercase tracking-[0.18em] text-text-muted">
                      Ansprechpartner ({customerContacts.length})
                    </p>
                    <div className="mt-2 grid gap-3 md:grid-cols-2 xl:grid-cols-3">
                      {customerContacts.map((contact) => (
                        <article key={contact.id} className="rounded border border-border-glow/50 bg-bg-base/30 p-3 text-xs">
                          <div className="flex items-start justify-between gap-2">
                            <div>
                              <p className="text-text-primary">
                                {[contact.first_name, contact.last_name].filter(Boolean).join(' ') || contact.last_name}
                              </p>
                              <p className="text-text-muted">{contact.position || '—'}</p>
                            </div>
                            <button
                              type="button"
                              className="rounded border border-border-glow/60 px-2 py-1 text-[10px] text-text-muted hover:text-text-primary"
                              onClick={() => {
                                setContactEditId(contact.id)
                                setContactEditForm({
                                  first_name: contact.first_name || '',
                                  last_name: contact.last_name || '',
                                  email: contact.email || '',
                                  phone: contact.phone || '',
                                  position: contact.position || '',
                                  notes: contact.notes || '',
                                  active: Boolean(contact.active),
                                })
                              }}
                            >
                              Stift
                            </button>
                          </div>
                          <p className="mt-2 text-text-muted">E-Mail: {contact.email || '—'}</p>
                          <p className="text-text-muted">Telefon: {contact.phone || '—'}</p>
                          {contactEditId === contact.id && contactEditForm && (
                            <div className="mt-3 grid gap-2">
                              <FormInput label="Vorname" value={contactEditForm.first_name} onChange={(v) => setContactEditForm((p) => ({ ...p, first_name: v }))} />
                              <FormInput label="Nachname" value={contactEditForm.last_name} onChange={(v) => setContactEditForm((p) => ({ ...p, last_name: v }))} />
                              <FormInput label="Position" value={contactEditForm.position} onChange={(v) => setContactEditForm((p) => ({ ...p, position: v }))} />
                              <FormInput label="E-Mail" value={contactEditForm.email} onChange={(v) => setContactEditForm((p) => ({ ...p, email: v }))} />
                              <FormInput label="Telefon" value={contactEditForm.phone} onChange={(v) => setContactEditForm((p) => ({ ...p, phone: v }))} />
                              <button
                                type="button"
                                className="askb-button-primary mt-1 px-3 py-2 text-[10px] uppercase tracking-[0.16em]"
                                onClick={() => {
                                  updateContactMutation.mutate({ id: contact.id, payload: contactEditForm })
                                }}
                                disabled={!contactEditForm.last_name?.trim() || updateContactMutation.isPending}
                              >
                                Kontakt speichern
                              </button>
                            </div>
                          )}
                        </article>
                      ))}
                      {!customerContacts.length && (
                        <p className="rounded border border-border-glow/40 bg-bg-base/20 p-3 text-sm text-text-muted">
                          Keine Ansprechpartner gefunden.
                        </p>
                      )}
                    </div>

                    <div className="mt-3 rounded border border-border-glow/50 p-3">
                      <button
                        type="button"
                        className="rounded border border-border-glow/60 px-3 py-2 text-[10px] uppercase tracking-[0.16em] text-text-muted hover:text-text-primary"
                        onClick={() => setExpandedContactForms((prev) => ({ ...prev, [row.id]: !prev[row.id] }))}
                      >
                        {expandedContactForms[row.id] ? 'Formular ausblenden' : 'Ansprechpartner hinzufügen'}
                      </button>
                      {expandedContactForms[row.id] && (
                        <>
                          <div className="mt-2 grid gap-2 md:grid-cols-2">
                            <FormInput
                              label="Vorname"
                              value={contactCreateForm.customer_id === String(row.id) ? contactCreateForm.first_name : ''}
                              onChange={(v) =>
                                setContactCreateForm((p) => ({ ...p, customer_id: String(row.id), first_name: v }))
                              }
                            />
                            <FormInput
                              label="Nachname"
                              value={contactCreateForm.customer_id === String(row.id) ? contactCreateForm.last_name : ''}
                              onChange={(v) =>
                                setContactCreateForm((p) => ({ ...p, customer_id: String(row.id), last_name: v }))
                              }
                            />
                            <FormInput
                              label="Position"
                              value={contactCreateForm.customer_id === String(row.id) ? contactCreateForm.position : ''}
                              onChange={(v) =>
                                setContactCreateForm((p) => ({ ...p, customer_id: String(row.id), position: v }))
                              }
                            />
                            <FormInput
                              label="E-Mail"
                              value={contactCreateForm.customer_id === String(row.id) ? contactCreateForm.email : ''}
                              onChange={(v) =>
                                setContactCreateForm((p) => ({ ...p, customer_id: String(row.id), email: v }))
                              }
                            />
                            <FormInput
                              label="Telefon"
                              value={contactCreateForm.customer_id === String(row.id) ? contactCreateForm.phone : ''}
                              onChange={(v) =>
                                setContactCreateForm((p) => ({ ...p, customer_id: String(row.id), phone: v }))
                              }
                            />
                          </div>
                          <button
                            type="button"
                            className="askb-button-primary mt-3 px-4 py-2 text-xs uppercase tracking-[0.18em]"
                            onClick={() => {
                              createContactMutation.mutate({
                                customer_id: row.id,
                                ...contactCreateForm,
                              })
                            }}
                            disabled={
                              contactCreateForm.customer_id !== String(row.id) ||
                              !contactCreateForm.last_name.trim() ||
                              createContactMutation.isPending
                            }
                          >
                            Ansprechpartner anlegen
                          </button>
                        </>
                      )}
                    </div>
                  </div>
                </div>
              </article>
            )
          })}
        </section>
      )}

      <section className="askb-card p-5">
        <p className="text-xs uppercase tracking-[0.24em] text-text-muted">Neuen Kunden anlegen</p>
        <div className="mt-3 grid gap-3 sm:grid-cols-2">
          <FormInput label="Firmenname" value={customerForm.company_name} onChange={(v) => setCustomerForm((p) => ({ ...p, company_name: v }))} />
          <FormInput label="Land" value={customerForm.country} onChange={(v) => setCustomerForm((p) => ({ ...p, country: v || 'Deutschland' }))} />
          <FormInput label="Straße" value={customerForm.street} onChange={(v) => setCustomerForm((p) => ({ ...p, street: v }))} />
          <FormInput label="Hausnummer" value={customerForm.house_number} onChange={(v) => setCustomerForm((p) => ({ ...p, house_number: v }))} />
          <FormInput label="Postleitzahl" value={customerForm.postal_code} onChange={(v) => setCustomerForm((p) => ({ ...p, postal_code: v }))} />
          <FormInput label="Ort" value={customerForm.city} onChange={(v) => setCustomerForm((p) => ({ ...p, city: v }))} />
        </div>
        <div className="mt-4 flex flex-wrap gap-2">
          <button
            type="button"
            className="askb-button-primary px-4 py-2 text-xs uppercase tracking-[0.18em]"
            disabled={!customerForm.company_name.trim() || createMutation.isPending}
            onClick={() => {
              createMutation.mutate({
                ...customerForm,
                company_name: customerForm.company_name.trim(),
                country: customerForm.country || 'Deutschland',
              })
            }}
          >
            Kunde anlegen
          </button>
        </div>
      </section>
      {notice && <p className="text-xs text-text-muted">{notice}</p>}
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
