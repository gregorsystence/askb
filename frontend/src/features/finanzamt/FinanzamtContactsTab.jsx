import { useEffect, useMemo, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { finanzenApi } from '../../lib/api'
import { FinanzamtListCard } from './FinanzamtListCard'
import {
  buildFinanzamtContactPayload,
  buildFinanzamtPayload,
  buildFinanzamtUpdatePayload,
  emptyFinanzamtContactForm,
  emptyFinanzamtForm,
  finanzamtContactFormFromRow,
  finanzamtFormFromRow,
} from './finanzamtContactForm'
import { FinanzamtContactEditor, FinanzamtForm } from './FinanzamtContactEditor'

function formatFinanzamtError(err) {
  const detail = err?.response?.data?.detail
  if (Array.isArray(detail)) return detail.map((entry) => entry?.msg || JSON.stringify(entry)).join(' | ')
  if (detail && typeof detail === 'object') return JSON.stringify(detail)
  const status = err?.response?.status
  if (status === 404) return 'API nicht erreichbar oder Route fehlt (Backend-Neustart nötig?)'
  return detail || err?.message || 'unbekannt'
}

function NoticeBanner({ notice }) {
  if (!notice) return null
  const isError = /fehler|nicht erreichbar|failed|unbekannt/i.test(notice)
  return (
    <p
      className={[
        'rounded border px-4 py-3 text-sm',
        isError
          ? 'border-danger/50 bg-danger/10 text-danger'
          : 'border-accent-soft/50 bg-accent-soft/10 text-text-primary',
      ].join(' ')}
      role="status"
    >
      {notice}
    </p>
  )
}

export function FinanzamtContactsTab({ mandantId, mandantLabel = '' }) {
  const qc = useQueryClient()
  const [q, setQ] = useState('')
  const [expandedId, setExpandedId] = useState(null)
  const [creatingNew, setCreatingNew] = useState(false)
  const [editingOfficeId, setEditingOfficeId] = useState(null)
  const [editingContact, setEditingContact] = useState(null)
  const [officeForm, setOfficeForm] = useState(() => emptyFinanzamtForm())
  const [contactForm, setContactForm] = useState(() => emptyFinanzamtContactForm())
  const [notice, setNotice] = useState('')

  const enabled = Boolean(mandantId?.trim())

  const officesQuery = useQuery({
    queryKey: ['finanzamt-offices', mandantId, q],
    queryFn: () => finanzenApi.finanzamt.listOffices({ mandant_id: mandantId, q: q || undefined }),
    enabled,
  })

  const contactsQuery = useQuery({
    queryKey: ['finanzamt-contacts-all', mandantId],
    queryFn: () => finanzenApi.finanzamt.listContacts({ mandant_id: mandantId }),
    enabled,
  })

  const rows = officesQuery.data || []

  const contactsByOffice = useMemo(() => {
    const map = new Map()
    for (const contact of contactsQuery.data || []) {
      const key = String(contact.finanzamt_id)
      if (!map.has(key)) map.set(key, [])
      map.get(key).push(contact)
    }
    for (const list of map.values()) {
      list.sort((a, b) => String(a.last_name || '').localeCompare(String(b.last_name || ''), 'de'))
    }
    return map
  }, [contactsQuery.data])

  function invalidateAll() {
    qc.invalidateQueries({ queryKey: ['finanzamt-offices'] })
    qc.invalidateQueries({ queryKey: ['finanzamt-contacts-all'] })
  }

  async function refreshLists() {
    await Promise.all([
      qc.refetchQueries({ queryKey: ['finanzamt-offices'] }),
      qc.refetchQueries({ queryKey: ['finanzamt-contacts-all'] }),
    ])
  }

  function closeOfficeEditor() {
    setEditingOfficeId(null)
    setOfficeForm(emptyFinanzamtForm())
  }

  function closeContactEditor() {
    setEditingContact(null)
    setContactForm(emptyFinanzamtContactForm())
  }

  function openCreateForm() {
    setCreatingNew(true)
    setExpandedId(null)
    closeOfficeEditor()
    closeContactEditor()
    setOfficeForm(emptyFinanzamtForm())
    setContactForm(emptyFinanzamtContactForm())
  }

  function closeCreateForm() {
    setCreatingNew(false)
    setOfficeForm(emptyFinanzamtForm())
    setContactForm(emptyFinanzamtContactForm())
  }

  function openOfficeEditor(row) {
    setCreatingNew(false)
    setExpandedId(String(row.id))
    setEditingOfficeId(String(row.id))
    setEditingContact(null)
    setContactForm(emptyFinanzamtContactForm())
    setOfficeForm(finanzamtFormFromRow(row))
  }

  function openContactEditor(finanzamtId, contact = null) {
    setCreatingNew(false)
    setExpandedId(String(finanzamtId))
    setEditingContact({ finanzamtId: String(finanzamtId), contactId: contact ? String(contact.id) : null })
    setEditingOfficeId(null)
    setContactForm(contact ? finanzamtContactFormFromRow(contact) : emptyFinanzamtContactForm())
  }

  function toggleExpand(rowId) {
    const id = String(rowId)
    if (expandedId === id) {
      setExpandedId(null)
      closeOfficeEditor()
      closeContactEditor()
      return
    }
    setExpandedId(id)
    closeOfficeEditor()
    closeContactEditor()
  }

  const prevMandantRef = useRef(null)

  useEffect(() => {
    if (prevMandantRef.current !== null && prevMandantRef.current !== mandantId) {
      setCreatingNew(false)
      setExpandedId(null)
      closeOfficeEditor()
      closeContactEditor()
      setNotice('')
    }
    prevMandantRef.current = mandantId
  }, [mandantId])

  // Leere Liste: Inline-Formular sofort anbieten (kein Datensatz vorhanden).
  useEffect(() => {
    if (!enabled || officesQuery.isLoading || officesQuery.isFetching) return
    if (rows.length === 0) {
      setCreatingNew(true)
    }
  }, [enabled, officesQuery.isLoading, officesQuery.isFetching, rows.length, mandantId])

  const createOfficeMutation = useMutation({
    mutationFn: (payload) => finanzenApi.finanzamt.createOffice(payload),
  })

  const updateOfficeMutation = useMutation({
    mutationFn: ({ id, payload }) => finanzenApi.finanzamt.updateOffice(id, payload),
    onSuccess: () => {
      invalidateAll()
    },
  })

  const deleteOfficeMutation = useMutation({
    mutationFn: (id) => finanzenApi.finanzamt.deleteOffice(id),
    onSuccess: () => {
      setNotice('Finanzamt gelöscht.')
      setExpandedId(null)
      closeOfficeEditor()
      invalidateAll()
    },
    onError: (err) => setNotice(`Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`),
  })

  const createContactMutation = useMutation({
    mutationFn: (payload) => finanzenApi.finanzamt.createContact(payload),
    onSuccess: () => {
      setNotice('Ansprechpartner angelegt.')
      setContactForm(emptyFinanzamtContactForm())
      invalidateAll()
    },
  })

  const updateContactMutation = useMutation({
    mutationFn: ({ id, payload }) => finanzenApi.finanzamt.updateContact(id, payload),
    onSuccess: () => {
      setNotice('Ansprechpartner gespeichert.')
      closeContactEditor()
      invalidateAll()
    },
  })

  const deleteContactMutation = useMutation({
    mutationFn: (id) => finanzenApi.finanzamt.deleteContact(id),
    onSuccess: () => {
      setNotice('Ansprechpartner gelöscht.')
      closeContactEditor()
      invalidateAll()
    },
    onError: (err) => setNotice(`Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`),
  })

  async function saveNewOffice() {
    if (!enabled) {
      setNotice('Fehler: Bitte zuerst Mandant auswählen.')
      return
    }
    setNotice('')
    try {
      const created = await createOfficeMutation.mutateAsync(buildFinanzamtPayload(officeForm, mandantId))
      const officeId = String(created.id)
      await refreshLists()
      setExpandedId(officeId)
      setCreatingNew(false)
      setOfficeForm(emptyFinanzamtForm())
      setContactForm(emptyFinanzamtContactForm())
      setNotice('Finanzamt gespeichert.')
    } catch (err) {
      setNotice(`Fehler Finanzamt: ${formatFinanzamtError(err)}`)
    }
  }

  async function saveOffice() {
    setNotice('')
    try {
      await updateOfficeMutation.mutateAsync({
        id: editingOfficeId,
        payload: buildFinanzamtUpdatePayload(officeForm),
      })
      await refreshLists()
      setNotice('Finanzamt gespeichert.')
      closeOfficeEditor()
    } catch (err) {
      setNotice(`Fehler Finanzamt: ${formatFinanzamtError(err)}`)
    }
  }

  async function saveContact() {
    if (!editingContact?.finanzamtId) return
    setNotice('')
    const payload = buildFinanzamtContactPayload(contactForm, editingContact.finanzamtId)
    try {
      if (editingContact.contactId) {
        await updateContactMutation.mutateAsync({ id: editingContact.contactId, payload })
      } else {
        await createContactMutation.mutateAsync(payload)
        closeContactEditor()
      }
      await refreshLists()
    } catch (err) {
      setNotice(`Fehler Ansprechpartner: ${formatFinanzamtError(err)}`)
    }
  }

  const officeSavePending = createOfficeMutation.isPending || updateOfficeMutation.isPending
  const contactSavePending = createContactMutation.isPending || updateContactMutation.isPending

  if (!enabled) {
    return (
      <section className="askb-card p-5">
        <p className="text-sm text-text-muted">Bitte oben einen Mandanten auswählen — danach können Finanzamt und Ansprechpartner angelegt werden.</p>
      </section>
    )
  }

  return (
    <div className="flex flex-col gap-4">
      <NoticeBanner notice={notice} />

      <section className="askb-card p-5">
        <p className="text-xs uppercase tracking-[0.24em] text-text-muted">Filter · {mandantLabel || 'Mandant'}</p>
        <div className="mt-3 grid gap-3 md:grid-cols-3">
          <input
            className="askb-input"
            placeholder="Nach Finanzamt filtern…"
            value={q}
            onChange={(event) => setQ(event.target.value)}
          />
          <div className="md:col-span-2 flex flex-wrap items-center justify-end gap-2">
            <button
              type="button"
              className="rounded border border-border-strong bg-accent-soft px-4 py-2 text-xs uppercase tracking-[0.18em] text-text-primary"
              onClick={openCreateForm}
            >
              Kontakt anlegen
            </button>
          </div>
        </div>
      </section>

      {creatingNew && (
        <section className="askb-card p-5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-xs uppercase tracking-[0.24em] text-text-muted">
              {rows.length === 0 ? 'Erstes Finanzamt anlegen' : 'Neues Finanzamt anlegen'}
            </p>
            {rows.length > 0 && (
              <button
                type="button"
                className="rounded border border-border-glow/60 px-3 py-1 text-[10px] uppercase tracking-[0.16em] text-text-muted hover:text-text-primary"
                onClick={closeCreateForm}
              >
                Schließen
              </button>
            )}
          </div>
          <FinanzamtForm form={officeForm} setForm={setOfficeForm} />
          <div className="mt-4 flex flex-wrap gap-2">
            <button
              type="button"
              className="askb-button-primary px-4 py-2 text-xs uppercase tracking-[0.18em]"
              disabled={officeSavePending}
              onClick={saveNewOffice}
            >
              Finanzamt speichern
            </button>
            {rows.length > 0 && (
              <button
                type="button"
                className="rounded border border-border-glow px-4 py-2 text-xs uppercase tracking-[0.18em] text-text-muted"
                onClick={closeCreateForm}
              >
                Abbrechen
              </button>
            )}
          </div>
          <p className="mt-3 text-xs text-text-muted">
            Ansprechpartner nach dem Speichern über die Karte unten (+ Ansprechpartner) anlegen.
          </p>
        </section>
      )}

      {officesQuery.isLoading && <p className="text-sm text-text-muted">Lade Finanzämter…</p>}

      {!creatingNew && !officesQuery.isLoading && rows.length === 0 && (
        <section className="askb-card p-5 text-center">
          <p className="text-sm text-text-muted">Noch kein Finanzamt für {mandantLabel || 'diesen Mandanten'}.</p>
          <button
            type="button"
            className="mt-3 rounded border border-border-strong bg-accent-soft px-4 py-2 text-xs uppercase tracking-[0.18em] text-text-primary"
            onClick={openCreateForm}
          >
            Erstes Finanzamt anlegen
          </button>
        </section>
      )}

      {rows.length > 0 && (
        <section className="askb-card p-5">
          <p className="text-xs uppercase tracking-[0.24em] text-text-muted">Finanzämter ({rows.length})</p>
          <div className="mt-3 flex flex-col gap-2">
            {rows.map((row) => (
              <FinanzamtListCard
                key={row.id}
                row={row}
                contacts={contactsByOffice.get(String(row.id)) || []}
                expanded={expandedId === String(row.id)}
                onToggleExpand={() => toggleExpand(row.id)}
                onEditOffice={() => openOfficeEditor(row)}
                onDeleteOffice={() => deleteOfficeMutation.mutate(row.id)}
                onEditContact={(contact) => openContactEditor(row.id, contact)}
                onDeleteContact={(contact) => deleteContactMutation.mutate(contact.id)}
                onAddContact={() => openContactEditor(row.id, null)}
                editingOffice={editingOfficeId === String(row.id)}
                officeForm={officeForm}
                setOfficeForm={setOfficeForm}
                onSaveOffice={saveOffice}
                onCancelOfficeEdit={closeOfficeEditor}
                officeSavePending={officeSavePending}
                editingContact={editingContact?.finanzamtId === String(row.id) ? editingContact : null}
                contactForm={contactForm}
                setContactForm={setContactForm}
                onSaveContact={saveContact}
                onCancelContactEdit={closeContactEditor}
                contactSavePending={contactSavePending}
              />
            ))}
          </div>
        </section>
      )}
    </div>
  )
}
