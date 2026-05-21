import { useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { supplierContactsApi, suppliersApi } from '../lib/api'
import { PencilIcon } from '../features/suppliers/PencilIcon'
import { SupplierContactEditor, SupplierForm } from '../features/suppliers/SupplierContactEditor'
import { SupplierContactsTable } from '../features/suppliers/SupplierContactsTable'
import { EmailLink } from '../components/EmailLink'
import {
  buildSupplierContactPayload,
  buildSupplierPayload,
  emptySupplierContactForm,
  emptySupplierForm,
  hasContactInput,
  supplierDisplayName,
  supplierHasMinimumData,
} from '../features/suppliers/supplierContactForm'

export function SuppliersPage() {
  const qc = useQueryClient()
  const [q, setQ] = useState('')
  const [sort, setSort] = useState('name_asc')
  const [editingId, setEditingId] = useState(null)
  const [form, setForm] = useState(emptySupplierForm)
  const [contactForm, setContactForm] = useState(emptySupplierContactForm)
  const [selectedContactId, setSelectedContactId] = useState(null)
  const [notice, setNotice] = useState('')

  const suppliersQuery = useQuery({
    queryKey: ['suppliers', q, sort],
    queryFn: () => suppliersApi.list({ q, sort }),
  })
  const rows = suppliersQuery.data || []

  const contactsQuery = useQuery({
    queryKey: ['supplier-contacts-all'],
    queryFn: () => supplierContactsApi.list(),
  })

  const contactsBySupplier = useMemo(() => {
    const map = new Map()
    for (const contact of contactsQuery.data || []) {
      const key = String(contact.supplier_id)
      if (!map.has(key)) map.set(key, [])
      map.get(key).push(contact)
    }
    for (const list of map.values()) {
      list.sort((a, b) => String(a.last_name || '').localeCompare(String(b.last_name || ''), 'de'))
    }
    return map
  }, [contactsQuery.data])

  const editingRow = useMemo(() => {
    if (!editingId || editingId === 'new') return null
    return rows.find((row) => String(row.id) === String(editingId)) || null
  }, [rows, editingId])

  const activeSupplierId = editingId === 'new' ? null : editingId

  function closeEditor() {
    setEditingId(null)
    setForm(emptySupplierForm())
    setContactForm(emptySupplierContactForm())
    setSelectedContactId(null)
  }

  function startEdit(row) {
    setEditingId(row.id)
    setSelectedContactId(null)
    setContactForm(emptySupplierContactForm())
    setForm({
      company: row.company || '',
      name: row.name || '',
      first_name: row.first_name || '',
      category: row.category || '',
      email: row.email || '',
      email_domain: row.email_domain || '',
      phone: row.phone || '',
      mobile_phone: row.mobile_phone || '',
      fax_number: row.fax_number || '',
      street: row.street || '',
      house_number: row.house_number || '',
      postal_code: row.postal_code || '',
      city: row.city || '',
      country: row.country || 'Deutschland',
      tax_id: row.tax_id || '',
      status: row.status || 'active',
      notes: row.notes || '',
    })
  }

  function startCreate() {
    setEditingId('new')
    setForm(emptySupplierForm())
    setContactForm(emptySupplierContactForm())
    setSelectedContactId(null)
  }

  const createMutation = useMutation({
    mutationFn: (payload) => suppliersApi.create(payload),
  })

  const updateMutation = useMutation({
    mutationFn: ({ id, payload }) => suppliersApi.update(id, payload),
    onSuccess: (saved) => {
      setNotice('Lieferant gespeichert.')
      setForm({
        company: saved.company || '',
        name: saved.name || '',
        first_name: saved.first_name || '',
        category: saved.category || '',
        email: saved.email || '',
        email_domain: saved.email_domain || '',
        phone: saved.phone || '',
        mobile_phone: saved.mobile_phone || '',
        fax_number: saved.fax_number || '',
        street: saved.street || '',
        house_number: saved.house_number || '',
        postal_code: saved.postal_code || '',
        city: saved.city || '',
        country: saved.country || 'Deutschland',
        tax_id: saved.tax_id || '',
        status: saved.status || 'active',
        notes: saved.notes || '',
      })
      qc.invalidateQueries({ queryKey: ['suppliers'] })
    },
    onError: (err) => setNotice(`Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`),
  })

  const createContactMutation = useMutation({
    mutationFn: (payload) => supplierContactsApi.create(payload),
    onSuccess: () => {
      setNotice('Ansprechpartner angelegt.')
      setContactForm(emptySupplierContactForm())
      setSelectedContactId(null)
      qc.invalidateQueries({ queryKey: ['supplier-contacts-all'] })
    },
    onError: (err) => setNotice(`Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`),
  })

  const updateContactMutation = useMutation({
    mutationFn: ({ id, payload }) => supplierContactsApi.update(id, payload),
    onSuccess: () => {
      setNotice('Ansprechpartner gespeichert.')
      setContactForm(emptySupplierContactForm())
      setSelectedContactId(null)
      qc.invalidateQueries({ queryKey: ['supplier-contacts-all'] })
    },
    onError: (err) => setNotice(`Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`),
  })

  async function saveNewSupplier() {
    if (!supplierHasMinimumData(form)) {
      setNotice('Bitte mindestens Firma oder Name (Einzelunternehmer) angeben.')
      return
    }
    try {
      const created = await createMutation.mutateAsync(buildSupplierPayload(form))
      if (hasContactInput(contactForm)) {
        await createContactMutation.mutateAsync(buildSupplierContactPayload(contactForm, created.id))
      } else {
        setNotice('Lieferant angelegt.')
      }
      closeEditor()
      qc.invalidateQueries({ queryKey: ['suppliers'] })
    } catch (err) {
      setNotice(`Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`)
    }
  }

  async function saveSupplier() {
    if (!supplierHasMinimumData(form)) {
      setNotice('Bitte mindestens Firma oder Name (Einzelunternehmer) angeben.')
      return
    }
    if (editingId === 'new') {
      await saveNewSupplier()
      return
    }
    const supplierId = editingRow?.id
    if (!supplierId) {
      setNotice('Lieferant nicht gefunden. Bitte Bearbeitung erneut öffnen.')
      return
    }
    try {
      await updateMutation.mutateAsync({ id: supplierId, payload: buildSupplierPayload(form) })
    } catch (err) {
      setNotice(`Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`)
    }
  }

  async function saveContact() {
    if (editingId === 'new') {
      await saveNewSupplier()
      return
    }
    const supplierId = editingRow?.id
    if (!supplierId) {
      setNotice('Lieferant nicht gefunden. Bitte Bearbeitung erneut öffnen.')
      return
    }
    if (!hasContactInput(contactForm)) {
      setNotice('Bitte mindestens E-Mail, Telefon, Name oder Position ausfüllen.')
      return
    }
    const payload = buildSupplierContactPayload(contactForm, supplierId)
    try {
      if (selectedContactId) {
        await updateContactMutation.mutateAsync({ id: selectedContactId, payload })
      } else {
        await createContactMutation.mutateAsync(payload)
      }
    } catch (err) {
      setNotice(`Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`)
    }
  }

  const editingContacts = activeSupplierId ? contactsBySupplier.get(String(activeSupplierId)) || [] : []
  const contactSavePending = createContactMutation.isPending || updateContactMutation.isPending
  const supplierSavePending = createMutation.isPending || updateMutation.isPending

  function renderContactSection({ showEditor = true, editorOnClose = null } = {}) {
    return (
      <>
        <hr className="border-border-glow/40" />
        <div>
          <p className="text-[10px] uppercase tracking-[0.18em] text-text-muted">Ansprechpartner</p>
          {activeSupplierId && (
            <SupplierContactsTable
              contacts={editingContacts}
              selectedContactId={selectedContactId}
              onRowClick={(contact) => {
                setSelectedContactId(contact.id)
                setContactForm({
                  first_name: contact.first_name || '',
                  last_name: contact.last_name || '',
                  email: contact.email || '',
                  phone: contact.phone || '',
                  position: contact.position || '',
                  notes: contact.notes || '',
                  active: Boolean(contact.active),
                })
              }}
            />
          )}
          {!activeSupplierId && (
            <p className="mt-2 text-xs text-text-muted">Optional — wird zusammen mit dem Lieferanten angelegt.</p>
          )}
        </div>
        {showEditor && (
          <SupplierContactEditor
            contactForm={contactForm}
            setContactForm={setContactForm}
            selectedContactId={selectedContactId}
            onNewContact={() => {
              setSelectedContactId(null)
              setContactForm(emptySupplierContactForm())
            }}
            onClose={editorOnClose}
            onSave={saveContact}
            saveDisabled={
              (editingId === 'new' && !supplierHasMinimumData(form))
              || (editingId !== 'new' && !hasContactInput(contactForm))
              || contactSavePending
            }
            saveLabel={
              editingId === 'new'
                ? 'Lieferant + Ansprechpartner anlegen'
                : (selectedContactId ? 'Ansprechpartner speichern' : 'Ansprechpartner anlegen')
            }
          />
        )}
      </>
    )
  }

  return (
    <div className="flex flex-col gap-6">
      <header>
        <p className="text-xs uppercase tracking-[0.32em] text-text-muted">Lieferanten</p>
        <h1 className="mt-2 font-display text-3xl tracking-[0.16em] uppercase">Lieferantenliste</h1>
        <p className="mt-2 text-sm text-text-muted">
          Stammdaten (Firma) und Ansprechpartner getrennt — Matching per Kontakt-E-Mail.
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
            onClick={startCreate}
          >
            Neuer Lieferant
          </button>
        </div>
      </section>

      {editingId === 'new' && (
        <section className="askb-card p-5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-xs uppercase tracking-[0.24em] text-text-muted">Neuen Lieferanten anlegen</p>
            <button
              type="button"
              className="rounded border border-border-glow/60 px-3 py-1 text-[10px] uppercase tracking-[0.16em] text-text-muted hover:text-text-primary"
              onClick={closeEditor}
            >
              Schließen
            </button>
          </div>
          <p className="mt-2 text-[10px] uppercase tracking-[0.16em] text-text-muted">Lieferant (Stammdaten)</p>
          <SupplierForm form={form} setForm={setForm} />
          <div className="mt-4 flex flex-wrap gap-2">
            <button
              type="button"
              className="askb-button-primary px-4 py-2 text-xs uppercase tracking-[0.18em]"
              disabled={!supplierHasMinimumData(form) || supplierSavePending}
              onClick={saveSupplier}
            >
              Lieferant anlegen
            </button>
            <button
              type="button"
              className="rounded border border-border-glow/60 px-4 py-2 text-xs uppercase tracking-[0.18em] text-text-muted"
              onClick={closeEditor}
            >
              Abbrechen
            </button>
          </div>
          {renderContactSection({ showEditor: true, editorOnClose: closeEditor })}
        </section>
      )}

      <section className="askb-card p-5">
        <p className="text-xs uppercase tracking-[0.24em] text-text-muted">Lieferanten ({rows.length})</p>
        <div className="mt-3 grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {rows.map((row) => {
            const contacts = contactsBySupplier.get(String(row.id)) || []
            const isEditing = String(editingId) === String(row.id)
            return (
              <article
                key={row.id}
                className={`rounded border p-4 ${isEditing ? 'border-accent-soft/60 bg-accent-soft/10' : 'border-border-glow/50 bg-bg-base/30'}`}
              >
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <p className="text-xs uppercase tracking-[0.2em] text-text-muted">Lieferant</p>
                    <h2 className="mt-1 text-sm text-text-primary">{supplierDisplayName(row)}</h2>
                  </div>
                  <div className="flex gap-1">
                    {isEditing ? (
                      <button
                        type="button"
                        className="rounded border border-border-glow/60 px-2 py-1 text-[10px] uppercase tracking-[0.14em] text-text-muted hover:text-text-primary"
                        onClick={closeEditor}
                      >
                        Schließen
                      </button>
                    ) : (
                      <button
                        type="button"
                        className="rounded border border-border-glow/60 p-1 text-text-muted hover:text-text-primary"
                        onClick={() => startEdit(row)}
                        aria-label={`Lieferant ${row.name} bearbeiten`}
                      >
                        <PencilIcon />
                      </button>
                    )}
                  </div>
                </div>

                {!isEditing && (
                  <>
                    <div className="mt-3 space-y-1 text-xs text-text-muted">
                      <p>{[row.street, row.house_number].filter(Boolean).join(' ') || '—'}</p>
                      <p>{[row.postal_code, row.city].filter(Boolean).join(' ') || '—'}</p>
                      <p>{row.country || '—'}</p>
                      <p>E-Mail: <EmailLink email={row.email} /></p>
                      <p>E-Mail-Domain: {row.email_domain || '—'}</p>
                      <p>Status: {row.status || '—'}</p>
                    </div>

                    <hr className="my-4 border-border-glow/40" />

                    <p className="text-[10px] uppercase tracking-[0.18em] text-text-muted">Ansprechpartner</p>
                    <SupplierContactsTable contacts={contacts} />
                  </>
                )}

                {isEditing && (
                  <div className="mt-4 space-y-4">
                    <p className="text-[10px] uppercase tracking-[0.18em] text-text-muted">Lieferant (Stammdaten)</p>
                    <SupplierForm form={form} setForm={setForm} />
                    <div className="flex flex-wrap gap-2">
                      <button
                        type="button"
                        className="askb-button-primary px-4 py-2 text-xs uppercase tracking-[0.18em]"
                        disabled={!supplierHasMinimumData(form) || supplierSavePending}
                        onClick={saveSupplier}
                      >
                        Lieferant speichern
                      </button>
                      <button
                        type="button"
                        className="rounded border border-border-glow/60 px-4 py-2 text-xs uppercase tracking-[0.18em] text-text-muted"
                        onClick={closeEditor}
                      >
                        Abbrechen
                      </button>
                    </div>
                    {renderContactSection({ showEditor: true, editorOnClose: closeEditor })}
                  </div>
                )}
              </article>
            )
          })}
          {!rows.length && <p className="text-sm text-text-muted">Keine Lieferanten gefunden.</p>}
        </div>
      </section>

      {notice && <p className="text-xs text-text-muted">{notice}</p>}
    </div>
  )
}
