import { useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { mandantBanksApi, mandantContactsApi, mandantsApi } from '../lib/api'
import { EmailLink } from '../components/EmailLink'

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
    email_domain: '',
  }
}

function emptyBankForm() {
  return {
    bankname: '',
    blz: '',
    iban: '',
    kontonummer: '',
    adresse: '',
    bank_aktiv: true,
  }
}

function bankSaveLabel(selectedBankId) {
  return selectedBankId ? 'Bankverbindung speichern' : 'Bankverbindung anlegen'
}

function emptyContactForm() {
  return {
    first_name: '',
    last_name: '',
    email: '',
    email_aliases: '',
    phone: '',
    mobile_phone: '',
    position: '',
    notes: '',
    active: true,
  }
}

function hasContactInput(contactForm) {
  return Boolean(
    contactForm.first_name.trim()
    || contactForm.last_name.trim()
    || contactForm.email.trim()
    || contactForm.email_aliases.trim()
    || contactForm.phone.trim()
    || contactForm.mobile_phone.trim()
    || contactForm.position.trim(),
  )
}

function parseEmailAliases(raw) {
  const values = String(raw || '')
    .split(/[;,]/)
    .map((value) => value.trim())
    .filter(Boolean)
  return values.length ? values : null
}

function formatEmailAliases(aliases) {
  if (!Array.isArray(aliases) || !aliases.length) return ''
  return aliases.join(', ')
}

function contactSaveLabel(selectedContactId) {
  return selectedContactId ? 'Ansprechpartner speichern' : 'Ansprechpartner anlegen'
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


export function MandantsPage() {
  const qc = useQueryClient()
  const [q, setQ] = useState('')
  const [editingId, setEditingId] = useState(null)
  const [form, setForm] = useState(emptyForm)
  const [contactForm, setContactForm] = useState(emptyContactForm)
  const [bankForm, setBankForm] = useState(emptyBankForm)
  const [selectedContactId, setSelectedContactId] = useState(null)
  const [selectedBankId, setSelectedBankId] = useState(null)
  const [notice, setNotice] = useState('')

  const mandantsQuery = useQuery({
    queryKey: ['mandants', q],
    queryFn: () => mandantsApi.list({ q: q || undefined }),
  })
  const rows = mandantsQuery.data || []

  const contactsQuery = useQuery({
    queryKey: ['mandant-contacts-all'],
    queryFn: () => mandantContactsApi.list(),
  })

  const banksQuery = useQuery({
    queryKey: ['mandant-banks-all'],
    queryFn: () => mandantBanksApi.list(),
  })

  const contactsByMandant = useMemo(() => {
    const map = new Map()
    for (const contact of contactsQuery.data || []) {
      const key = String(contact.mandant_id)
      if (!map.has(key)) map.set(key, [])
      map.get(key).push(contact)
    }
    for (const list of map.values()) {
      list.sort((a, b) => String(a.last_name || '').localeCompare(String(b.last_name || ''), 'de'))
    }
    return map
  }, [contactsQuery.data])

  const banksByMandant = useMemo(() => {
    const map = new Map()
    for (const bank of banksQuery.data || []) {
      const key = String(bank.mandant_id)
      if (!map.has(key)) map.set(key, [])
      map.get(key).push(bank)
    }
    for (const list of map.values()) {
      list.sort((a, b) => String(a.bankname || '').localeCompare(String(b.bankname || ''), 'de'))
    }
    return map
  }, [banksQuery.data])

  const editingRow = useMemo(() => {
    if (!editingId || editingId === 'new') return null
    return rows.find((row) => String(row.id) === String(editingId)) || null
  }, [rows, editingId])

  function closeEditor() {
    setEditingId(null)
    setForm(emptyForm())
    setContactForm(emptyContactForm())
    setBankForm(emptyBankForm())
    setSelectedContactId(null)
    setSelectedBankId(null)
  }

  function startEdit(row) {
    setEditingId(row.id)
    setSelectedContactId(null)
    setSelectedBankId(null)
    setContactForm(emptyContactForm())
    setBankForm(emptyBankForm())
    setForm({
      company_name: row.company_name || '',
      street: row.street || '',
      house_number: row.house_number || '',
      postal_code: row.postal_code || '',
      city: row.city || '',
      country: row.country || 'Deutschland',
      status: row.status || 'active',
      notes: row.notes || '',
      email_domain: row.email_domain || '',
    })
  }

  function startCreate() {
    setEditingId('new')
    setForm(emptyForm())
    setContactForm(emptyContactForm())
    setBankForm(emptyBankForm())
    setSelectedContactId(null)
    setSelectedBankId(null)
  }

  const createMutation = useMutation({
    mutationFn: (payload) => mandantsApi.create(payload),
    onSuccess: () => {
      setNotice('Mandant angelegt.')
      closeEditor()
      qc.invalidateQueries({ queryKey: ['mandants'] })
    },
    onError: (err) => setNotice(`Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`),
  })

  const updateMutation = useMutation({
    mutationFn: ({ id, payload }) => mandantsApi.update(id, payload),
    onSuccess: (saved) => {
      setNotice('Mandant gespeichert.')
      setForm({
        company_name: saved.company_name || '',
        street: saved.street || '',
        house_number: saved.house_number || '',
        postal_code: saved.postal_code || '',
        city: saved.city || '',
        country: saved.country || 'Deutschland',
        status: saved.status || 'active',
        notes: saved.notes || '',
        email_domain: saved.email_domain || '',
      })
      qc.invalidateQueries({ queryKey: ['mandants'] })
    },
    onError: (err) => setNotice(`Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`),
  })

  const createContactMutation = useMutation({
    mutationFn: (payload) => mandantContactsApi.create(payload),
    onSuccess: () => {
      setNotice('Ansprechpartner angelegt.')
      setContactForm(emptyContactForm())
      setSelectedContactId(null)
      qc.invalidateQueries({ queryKey: ['mandant-contacts-all'] })
    },
    onError: (err) => setNotice(`Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`),
  })

  const updateContactMutation = useMutation({
    mutationFn: ({ id, payload }) => mandantContactsApi.update(id, payload),
    onSuccess: () => {
      setNotice('Ansprechpartner gespeichert.')
      setContactForm(emptyContactForm())
      setSelectedContactId(null)
      qc.invalidateQueries({ queryKey: ['mandant-contacts-all'] })
    },
    onError: (err) => setNotice(`Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`),
  })

  const createBankMutation = useMutation({
    mutationFn: (payload) => mandantBanksApi.create(payload),
    onSuccess: () => {
      setNotice('Bankverbindung angelegt.')
      setBankForm(emptyBankForm())
      setSelectedBankId(null)
      qc.invalidateQueries({ queryKey: ['mandant-banks-all'] })
    },
    onError: (err) => setNotice(`Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`),
  })

  const updateBankMutation = useMutation({
    mutationFn: ({ id, payload }) => mandantBanksApi.update(id, payload),
    onSuccess: () => {
      setNotice('Bankverbindung gespeichert.')
      setBankForm(emptyBankForm())
      setSelectedBankId(null)
      qc.invalidateQueries({ queryKey: ['mandant-banks-all'] })
    },
    onError: (err) => setNotice(`Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`),
  })

  async function saveMandant() {
    const payload = {
      ...form,
      company_name: form.company_name.trim(),
      country: form.country || 'Deutschland',
    }
    if (!payload.company_name) {
      setNotice('Bitte Firmenname angeben.')
      return
    }
    if (editingId === 'new') {
      createMutation.mutate(payload)
      return
    }
    const mandantId = editingRow?.id
    if (!mandantId) {
      setNotice('Mandant nicht gefunden. Bitte Bearbeitung erneut öffnen.')
      return
    }
    try {
      await updateMutation.mutateAsync({ id: mandantId, payload })
    } catch (err) {
      setNotice(`Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`)
    }
  }

  async function saveContact() {
    if (editingId === 'new') {
      setNotice('Bitte zuerst den Mandanten anlegen, bevor Ansprechpartner gespeichert werden.')
      return
    }
    const mandantId = editingRow?.id
    if (!mandantId) {
      setNotice('Mandant nicht gefunden. Bitte Bearbeitung erneut öffnen.')
      return
    }
    if (!hasContactInput(contactForm)) {
      setNotice('Bitte mindestens E-Mail, Telefon, Name oder Position ausfüllen.')
      return
    }
    if (!selectedContactId && !contactForm.last_name.trim()) {
      setNotice('Bitte Nachname für neuen Ansprechpartner angeben.')
      return
    }
    const payload = {
      mandant_id: mandantId,
      first_name: contactForm.first_name.trim() || null,
      last_name: contactForm.last_name.trim() || null,
      email: contactForm.email.trim() || null,
      email_aliases: parseEmailAliases(contactForm.email_aliases),
      phone: contactForm.phone.trim() || null,
      mobile_phone: contactForm.mobile_phone.trim() || null,
      position: contactForm.position.trim() || null,
      notes: contactForm.notes.trim() || null,
      active: Boolean(contactForm.active),
    }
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

  async function saveBank() {
    if (editingId === 'new') {
      setNotice('Bitte zuerst den Mandanten anlegen, bevor Bankverbindungen gespeichert werden.')
      return
    }
    const mandantId = editingRow?.id
    if (!mandantId) {
      setNotice('Mandant nicht gefunden. Bitte Bearbeitung erneut öffnen.')
      return
    }
    if (!bankForm.bankname.trim()) {
      setNotice('Bitte Bankname angeben.')
      return
    }
    const payload = {
      mandant_id: mandantId,
      bankname: bankForm.bankname.trim(),
      blz: bankForm.blz.trim() || null,
      iban: bankForm.iban.trim() || null,
      kontonummer: bankForm.kontonummer.trim() || null,
      adresse: bankForm.adresse.trim() || null,
      bank_aktiv: Boolean(bankForm.bank_aktiv),
    }
    try {
      if (selectedBankId) {
        await updateBankMutation.mutateAsync({ id: selectedBankId, payload })
      } else {
        await createBankMutation.mutateAsync(payload)
      }
    } catch (err) {
      setNotice(`Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`)
    }
  }

  const editingContacts = editingRow ? contactsByMandant.get(String(editingRow.id)) || [] : []
  const editingBanks = editingRow ? banksByMandant.get(String(editingRow.id)) || [] : []
  const contactSavePending = createContactMutation.isPending || updateContactMutation.isPending
  const bankSavePending = createBankMutation.isPending || updateBankMutation.isPending
  const mandantSavePending = createMutation.isPending || updateMutation.isPending

  return (
    <div className="flex flex-col gap-6">
      <header>
        <p className="text-xs uppercase tracking-[0.32em] text-text-muted">Mandanten</p>
        <h1 className="mt-2 font-display text-3xl tracking-[0.16em] uppercase">Mandantenliste</h1>
        <p className="mt-2 text-sm text-text-muted">
          Stammdaten und Ansprechpartner (Vorname/Nachname für Rechnungs-Empfänger-Prefill).
        </p>
      </header>

      <section className="askb-card p-5">
        <p className="text-xs uppercase tracking-[0.24em] text-text-muted">Filter</p>
        <div className="mt-3 grid gap-3 md:grid-cols-2">
          <input
            className="askb-input"
            placeholder="Nach Mandant oder Ort filtern..."
            value={q}
            onChange={(event) => setQ(event.target.value)}
          />
          <button
            type="button"
            className="rounded border border-border-glow/60 px-3 py-2 text-xs uppercase tracking-[0.18em] text-text-muted hover:text-text-primary"
            onClick={startCreate}
          >
            Neuer Mandant
          </button>
        </div>
      </section>

      {editingId === 'new' && (
        <section className="askb-card p-5">
          <p className="text-xs uppercase tracking-[0.24em] text-text-muted">Neuen Mandanten anlegen</p>
          <MandantForm form={form} setForm={setForm} />
          <div className="mt-4 flex flex-wrap gap-2">
            <button
              type="button"
              className="askb-button-primary px-4 py-2 text-xs uppercase tracking-[0.18em]"
              disabled={!form.company_name.trim() || createMutation.isPending}
              onClick={saveMandant}
            >
              Mandant anlegen
            </button>
            <button
              type="button"
              className="rounded border border-border-glow/60 px-4 py-2 text-xs uppercase tracking-[0.18em] text-text-muted"
              onClick={closeEditor}
            >
              Abbrechen
            </button>
          </div>
        </section>
      )}

      <section className="askb-card p-5">
        <p className="text-xs uppercase tracking-[0.24em] text-text-muted">Mandanten ({rows.length})</p>
        <div className="mt-3 grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {rows.map((row) => {
            const contacts = contactsByMandant.get(String(row.id)) || []
            const isEditing = String(editingId) === String(row.id)
            return (
              <article
                key={row.id}
                className={`rounded border p-4 ${isEditing ? 'border-accent-soft/60 bg-accent-soft/10' : 'border-border-glow/50 bg-bg-base/30'}`}
              >
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <p className="text-xs uppercase tracking-[0.2em] text-text-muted">Mandant</p>
                    <h2 className="mt-1 text-sm text-text-primary">{row.company_name}</h2>
                  </div>
                  {!isEditing && (
                    <button
                      type="button"
                      className="rounded border border-border-glow/60 p-1 text-text-muted hover:text-text-primary"
                      onClick={() => startEdit(row)}
                      aria-label={`Mandant ${row.company_name} bearbeiten`}
                    >
                      <PencilIcon />
                    </button>
                  )}
                </div>

                {!isEditing && (
                  <>
                    <div className="mt-3 space-y-1 text-xs text-text-muted">
                      <p>{[row.street, row.house_number].filter(Boolean).join(' ') || '—'}</p>
                      <p>{[row.postal_code, row.city].filter(Boolean).join(' ') || '—'}</p>
                      <p>{row.country || '—'}</p>
                      <p>E-Mail-Domain: {row.email_domain || '—'}</p>
                      <p>Status: {row.status || '—'}</p>
                    </div>

                    <hr className="my-4 border-border-glow/40" />

                    <p className="text-[10px] uppercase tracking-[0.18em] text-text-muted">Ansprechpartner</p>
                    <ContactsTable contacts={contacts} />
                  </>
                )}

                {isEditing && (
                  <div className="mt-4 space-y-4">
                    <MandantForm form={form} setForm={setForm} />
                    <div className="flex flex-wrap gap-2">
                      <button
                        type="button"
                        className="askb-button-primary px-4 py-2 text-xs uppercase tracking-[0.18em]"
                        disabled={!form.company_name.trim() || mandantSavePending}
                        onClick={saveMandant}
                      >
                        Mandant speichern
                      </button>
                      <button
                        type="button"
                        className="rounded border border-border-glow/60 px-4 py-2 text-xs uppercase tracking-[0.18em] text-text-muted"
                        onClick={closeEditor}
                      >
                        Abbrechen
                      </button>
                    </div>

                    <hr className="border-border-glow/40" />

                    <div>
                      <p className="text-[10px] uppercase tracking-[0.18em] text-text-muted">Ansprechpartner</p>
                      <ContactsTable
                        contacts={editingContacts}
                        selectedContactId={selectedContactId}
                        onRowClick={(contact) => {
                          setSelectedContactId(contact.id)
                          setContactForm({
                            first_name: contact.first_name || '',
                            last_name: contact.last_name || '',
                            email: contact.email || '',
                            email_aliases: formatEmailAliases(contact.email_aliases),
                            phone: contact.phone || '',
                            mobile_phone: contact.mobile_phone || '',
                            position: contact.position || '',
                            notes: contact.notes || '',
                            active: Boolean(contact.active),
                          })
                        }}
                      />
                    </div>

                    <ContactEditor
                      contactForm={contactForm}
                      setContactForm={setContactForm}
                      selectedContactId={selectedContactId}
                      onNewContact={() => {
                        setSelectedContactId(null)
                        setContactForm(emptyContactForm())
                      }}
                      onSave={saveContact}
                      saveDisabled={
                        (editingId !== 'new' && !hasContactInput(contactForm))
                        || (!selectedContactId && !contactForm.last_name.trim())
                        || contactSavePending
                      }
                      saveLabel={contactSaveLabel(selectedContactId)}
                    />

                    <hr className="border-border-glow/40" />

                    <div>
                      <p className="text-[10px] uppercase tracking-[0.18em] text-text-muted">Bankverbindungen</p>
                      <BanksTable
                        banks={editingBanks}
                        selectedBankId={selectedBankId}
                        onRowClick={(bank) => {
                          setSelectedBankId(bank.id)
                          setBankForm({
                            bankname: bank.bankname || '',
                            blz: bank.blz || '',
                            iban: bank.iban || '',
                            kontonummer: bank.kontonummer || '',
                            adresse: bank.adresse || '',
                            bank_aktiv: Boolean(bank.bank_aktiv),
                          })
                        }}
                      />
                    </div>

                    <BankEditor
                      bankForm={bankForm}
                      setBankForm={setBankForm}
                      selectedBankId={selectedBankId}
                      onNewBank={() => {
                        setSelectedBankId(null)
                        setBankForm(emptyBankForm())
                      }}
                      onSave={saveBank}
                      saveDisabled={!bankForm.bankname.trim() || bankSavePending}
                      saveLabel={bankSaveLabel(selectedBankId)}
                    />
                  </div>
                )}
              </article>
            )
          })}
          {!rows.length && <p className="text-sm text-text-muted">Keine Mandanten gefunden.</p>}
        </div>
      </section>

      {notice && <p className="text-xs text-text-muted">{notice}</p>}
    </div>
  )
}

function BanksTable({ banks, onRowClick, selectedBankId = null }) {
  if (!banks.length) {
    return <p className="mt-2 text-xs text-text-muted">Keine Bankverbindungen hinterlegt.</p>
  }

  return (
    <div className="mt-2 overflow-x-auto">
      <table className="w-full min-w-[420px] border-collapse text-xs">
        <thead>
          <tr className="border-b border-border-glow/40 text-left text-[10px] uppercase tracking-[0.14em] text-text-muted">
            <th className="px-1 py-2 font-normal">Bank</th>
            <th className="px-1 py-2 font-normal">IBAN</th>
            <th className="px-1 py-2 font-normal">BLZ</th>
            <th className="px-1 py-2 font-normal">Aktiv</th>
          </tr>
        </thead>
        <tbody>
          {banks.map((bank) => (
            <tr
              key={bank.id}
              className={`border-b border-border-glow/20 text-text-primary ${onRowClick ? 'cursor-pointer hover:bg-bg-base/40' : ''} ${String(selectedBankId) === String(bank.id) ? 'bg-accent-soft/10' : ''}`}
              onClick={onRowClick ? () => onRowClick(bank) : undefined}
            >
              <td className="px-1 py-2 align-top">{bank.bankname || '—'}</td>
              <td className="px-1 py-2 align-top break-all">{bank.iban || '—'}</td>
              <td className="px-1 py-2 align-top">{bank.blz || '—'}</td>
              <td className="px-1 py-2 align-top">{bank.bank_aktiv ? 'ja' : 'nein'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function BankEditor({
  bankForm,
  setBankForm,
  selectedBankId,
  onNewBank,
  onSave,
  saveDisabled,
  saveLabel,
}) {
  return (
    <div className="rounded border border-border-glow/40 bg-bg-base/20 p-3">
      <div className="flex flex-wrap gap-2">
        {selectedBankId && (
          <button
            type="button"
            className="rounded border border-border-glow/60 px-3 py-1 text-[10px] uppercase tracking-[0.16em] text-text-muted"
            onClick={onNewBank}
          >
            Bankverbindung hinzufügen
          </button>
        )}
      </div>
      <div className="mt-3 grid gap-3 sm:grid-cols-2">
        <FormInput label="Bankname" value={bankForm.bankname} onChange={(v) => setBankForm((p) => ({ ...p, bankname: v }))} />
        <FormInput label="IBAN" value={bankForm.iban} onChange={(v) => setBankForm((p) => ({ ...p, iban: v }))} />
        <FormInput label="BLZ" value={bankForm.blz} onChange={(v) => setBankForm((p) => ({ ...p, blz: v }))} />
        <FormInput label="Kontonummer" value={bankForm.kontonummer} onChange={(v) => setBankForm((p) => ({ ...p, kontonummer: v }))} />
        <label className="sm:col-span-2 flex flex-col gap-1">
          <span className="text-xs uppercase tracking-[0.18em] text-text-muted">Adresse</span>
          <textarea
            className="askb-input min-h-[70px]"
            value={bankForm.adresse}
            onChange={(event) => setBankForm((p) => ({ ...p, adresse: event.target.value }))}
          />
        </label>
        <label className="flex items-center gap-2 text-sm text-text-primary">
          <input
            type="checkbox"
            checked={Boolean(bankForm.bank_aktiv)}
            onChange={(e) => setBankForm((p) => ({ ...p, bank_aktiv: e.target.checked }))}
          />
          Aktiv
        </label>
      </div>
      <div className="mt-4">
        <button
          type="button"
          className="askb-button-primary px-4 py-2 text-xs uppercase tracking-[0.18em]"
          disabled={saveDisabled}
          onClick={onSave}
        >
          {saveLabel}
        </button>
      </div>
    </div>
  )
}

function ContactsTable({ contacts, onRowClick, selectedContactId = null }) {
  if (!contacts.length) {
    return <p className="mt-2 text-xs text-text-muted">Keine Ansprechpartner hinterlegt.</p>
  }

  return (
    <div className="mt-2 overflow-x-auto">
      <table className="w-full min-w-[420px] border-collapse text-xs">
        <thead>
          <tr className="border-b border-border-glow/40 text-left text-[10px] uppercase tracking-[0.14em] text-text-muted">
            <th className="px-1 py-2 font-normal">Vorname</th>
            <th className="px-1 py-2 font-normal">Nachname</th>
            <th className="px-1 py-2 font-normal">Festnetz</th>
            <th className="px-1 py-2 font-normal">Mobil</th>
            <th className="px-1 py-2 font-normal">E-Mail</th>
          </tr>
        </thead>
        <tbody>
          {contacts.map((contact) => (
            <tr
              key={contact.id}
              className={`border-b border-border-glow/20 text-text-primary ${onRowClick ? 'cursor-pointer hover:bg-bg-base/40' : ''} ${String(selectedContactId) === String(contact.id) ? 'bg-accent-soft/10' : ''}`}
              onClick={onRowClick ? () => onRowClick(contact) : undefined}
            >
              <td className="px-1 py-2 align-top">{contact.first_name || '—'}</td>
              <td className="px-1 py-2 align-top">{contact.last_name || '—'}</td>
              <td className="px-1 py-2 align-top">{contact.phone || '—'}</td>
              <td className="px-1 py-2 align-top">{contact.mobile_phone || '—'}</td>
              <td className="px-1 py-2 align-top break-all"><EmailLink email={contact.email} stopPropagation /></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function MandantForm({ form, setForm }) {
  return (
    <div className="mt-3 grid gap-3 sm:grid-cols-2">
      <FormInput label="Firmenname" value={form.company_name} onChange={(value) => setForm((prev) => ({ ...prev, company_name: value }))} />
      <FormInput label="Land" value={form.country} onChange={(value) => setForm((prev) => ({ ...prev, country: value }))} />
      <FormInput label="Strasse" value={form.street} onChange={(value) => setForm((prev) => ({ ...prev, street: value }))} />
      <FormInput label="Hausnummer" value={form.house_number} onChange={(value) => setForm((prev) => ({ ...prev, house_number: value }))} />
      <FormInput label="PLZ" value={form.postal_code} onChange={(value) => setForm((prev) => ({ ...prev, postal_code: value }))} />
      <FormInput label="Ort" value={form.city} onChange={(value) => setForm((prev) => ({ ...prev, city: value }))} />
      <FormInput label="E-Mail-Domain" value={form.email_domain} onChange={(value) => setForm((prev) => ({ ...prev, email_domain: value }))} />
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
        <span className="text-xs uppercase tracking-[0.18em] text-text-muted">Notizen</span>
        <textarea
          className="askb-input min-h-[90px]"
          value={form.notes}
          onChange={(event) => setForm((prev) => ({ ...prev, notes: event.target.value }))}
        />
      </label>
    </div>
  )
}

function ContactEditor({
  contactForm,
  setContactForm,
  selectedContactId,
  onNewContact,
  onSave,
  saveDisabled,
  saveLabel,
}) {
  return (
    <div className="rounded border border-border-glow/40 bg-bg-base/20 p-3">
      <div className="flex flex-wrap gap-2">
        {selectedContactId && (
          <button
            type="button"
            className="rounded border border-border-glow/60 px-3 py-1 text-[10px] uppercase tracking-[0.16em] text-text-muted"
            onClick={onNewContact}
          >
            Neuer Ansprechpartner
          </button>
        )}
      </div>
      <div className="mt-3 grid gap-3 sm:grid-cols-2">
        <FormInput label="Vorname" value={contactForm.first_name} onChange={(v) => setContactForm((p) => ({ ...p, first_name: v }))} />
        <FormInput label="Nachname" value={contactForm.last_name} onChange={(v) => setContactForm((p) => ({ ...p, last_name: v }))} />
        <FormInput label="Festnetz" value={contactForm.phone} onChange={(v) => setContactForm((p) => ({ ...p, phone: v }))} />
        <FormInput label="Mobil" value={contactForm.mobile_phone} onChange={(v) => setContactForm((p) => ({ ...p, mobile_phone: v }))} />
        <FormInput label="E-Mail" value={contactForm.email} onChange={(v) => setContactForm((p) => ({ ...p, email: v }))} />
        <FormInput label="E-Mail-Aliase" value={contactForm.email_aliases} onChange={(v) => setContactForm((p) => ({ ...p, email_aliases: v }))} />
        <FormInput label="Position" value={contactForm.position} onChange={(v) => setContactForm((p) => ({ ...p, position: v }))} />
        <label className="flex items-center gap-2 text-sm text-text-primary">
          <input
            type="checkbox"
            checked={Boolean(contactForm.active)}
            onChange={(e) => setContactForm((p) => ({ ...p, active: e.target.checked }))}
          />
          Aktiv
        </label>
      </div>
      <div className="mt-4">
        <button
          type="button"
          className="askb-button-primary px-4 py-2 text-xs uppercase tracking-[0.18em]"
          disabled={saveDisabled}
          onClick={onSave}
        >
          {saveLabel}
        </button>
      </div>
    </div>
  )
}

function FormInput({ label, value, onChange }) {
  return (
    <label className="flex flex-col gap-1">
      <span className="text-xs uppercase tracking-[0.18em] text-text-muted">{label}</span>
      <input className="askb-input" value={value || ''} onChange={(event) => onChange(event.target.value)} />
    </label>
  )
}
