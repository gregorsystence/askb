import { useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { supplierContactsApi, suppliersApi } from '../lib/api'
import { ConfirmDeleteDialog } from '../features/entities/ConfirmDeleteDialog'
import { buildDeleteDialogCopy, ENTITY_DELETE_CONFIG } from '../features/entities/entityDeleteConfig'
import { SupplierContactEditor, SupplierForm } from '../features/suppliers/SupplierContactEditor'
import { SupplierListCard } from '../features/suppliers/SupplierListCard'
import { BankingAccountModal } from '../components/banking/BankingAccountModal'
import {
  buildSupplierContactPayload,
  buildSupplierPayload,
  emptySupplierContactForm,
  emptySupplierForm,
  hasContactInput,
  supplierContactFormFromRow,
  supplierFormFromRow,
  supplierHasMinimumData,
  supplierDisplayName,
} from '../features/suppliers/supplierContactForm'

export function SuppliersPage() {
  const qc = useQueryClient()
  const [q, setQ] = useState('')
  const [sort, setSort] = useState('name_asc')
  const [expandedId, setExpandedId] = useState(null)
  const [creatingNew, setCreatingNew] = useState(false)
  const [editingSupplierId, setEditingSupplierId] = useState(null)
  const [editingContact, setEditingContact] = useState(null)
  const [supplierForm, setSupplierForm] = useState(emptySupplierForm)
  const [contactForm, setContactForm] = useState(emptySupplierContactForm)
  const [deleteTarget, setDeleteTarget] = useState(null)
  const [notice, setNotice] = useState('')
  const [bankModalOwnerId, setBankModalOwnerId] = useState(null)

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

  function invalidateAll() {
    qc.invalidateQueries({ queryKey: ['suppliers'] })
    qc.invalidateQueries({ queryKey: ['supplier-contacts-all'] })
  }

  function closeSupplierEditor() {
    setEditingSupplierId(null)
    setSupplierForm(emptySupplierForm())
  }

  function closeContactEditor() {
    setEditingContact(null)
    setContactForm(emptySupplierContactForm())
  }

  function openSupplierEditor(row) {
    setExpandedId(String(row.id))
    setEditingSupplierId(String(row.id))
    setEditingContact(null)
    setContactForm(emptySupplierContactForm())
    setSupplierForm(supplierFormFromRow(row))
  }

  function openContactEditor(supplierId, contact = null) {
    setExpandedId(String(supplierId))
    setEditingContact({ supplierId: String(supplierId), contactId: contact ? String(contact.id) : null })
    setEditingSupplierId(null)
    setContactForm(contact ? supplierContactFormFromRow(contact) : emptySupplierContactForm())
  }

  function toggleExpand(rowId) {
    const id = String(rowId)
    if (expandedId === id) {
      setExpandedId(null)
      closeSupplierEditor()
      closeContactEditor()
      return
    }
    setExpandedId(id)
    closeSupplierEditor()
    closeContactEditor()
  }

  const createMutation = useMutation({
    mutationFn: (payload) => suppliersApi.create(payload),
    onSuccess: () => {
      setNotice('Lieferant angelegt.')
      invalidateAll()
    },
    onError: (err) => setNotice(`Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`),
  })

  const updateMutation = useMutation({
    mutationFn: ({ id, payload }) => suppliersApi.update(id, payload),
    onSuccess: () => {
      setNotice('Lieferant gespeichert.')
      closeSupplierEditor()
      invalidateAll()
    },
    onError: (err) => setNotice(`Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`),
  })

  const createContactMutation = useMutation({
    mutationFn: (payload) => supplierContactsApi.create(payload),
    onSuccess: () => {
      setNotice('Ansprechpartner angelegt.')
      closeContactEditor()
      invalidateAll()
    },
    onError: (err) => setNotice(`Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`),
  })

  const updateContactMutation = useMutation({
    mutationFn: ({ id, payload }) => supplierContactsApi.update(id, payload),
    onSuccess: () => {
      setNotice('Ansprechpartner gespeichert.')
      closeContactEditor()
      invalidateAll()
    },
    onError: (err) => setNotice(`Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`),
  })

  const deleteMutation = useMutation({
    mutationFn: ({ kind, id }) => ENTITY_DELETE_CONFIG[kind].deleteFn(id),
    onSuccess: () => {
      setNotice('Eintrag gelöscht.')
      setDeleteTarget(null)
      closeSupplierEditor()
      closeContactEditor()
      setExpandedId(null)
      invalidateAll()
    },
    onError: (err) => setNotice(`Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`),
  })

  async function saveNewSupplier() {
    if (!supplierHasMinimumData(supplierForm)) {
      setNotice('Bitte mindestens Firma oder Name (Einzelunternehmer) angeben.')
      return
    }
    try {
      const created = await createMutation.mutateAsync(buildSupplierPayload(supplierForm))
      if (hasContactInput(contactForm)) {
        await createContactMutation.mutateAsync(buildSupplierContactPayload(contactForm, created.id))
      }
      setCreatingNew(false)
      setSupplierForm(emptySupplierForm())
      setContactForm(emptySupplierContactForm())
    } catch {
      // notice via mutation
    }
  }

  async function saveSupplier() {
    if (!supplierHasMinimumData(supplierForm)) {
      setNotice('Bitte mindestens Firma oder Name (Einzelunternehmer) angeben.')
      return
    }
    await updateMutation.mutateAsync({ id: editingSupplierId, payload: buildSupplierPayload(supplierForm) })
  }

  async function saveContact() {
    if (!editingContact?.supplierId) return
    if (!hasContactInput(contactForm)) {
      setNotice('Bitte mindestens E-Mail, Telefon, Name oder Position ausfüllen.')
      return
    }
    const payload = buildSupplierContactPayload(contactForm, editingContact.supplierId)
    if (editingContact.contactId) {
      await updateContactMutation.mutateAsync({ id: editingContact.contactId, payload })
    } else {
      await createContactMutation.mutateAsync(payload)
    }
  }

  const deleteDialogCopy = deleteTarget
    ? buildDeleteDialogCopy(deleteTarget.kind, deleteTarget.label)
    : { title: '', message: '' }

  const supplierSavePending = createMutation.isPending || updateMutation.isPending
  const contactSavePending = createContactMutation.isPending || updateContactMutation.isPending

  return (
    <div className="flex flex-col gap-6">
      <header>
        <p className="text-xs uppercase tracking-[0.32em] text-text-muted">Lieferanten</p>
        <h1 className="mt-2 font-display text-3xl tracking-[0.16em] uppercase">Lieferantenliste</h1>
        <p className="mt-2 text-sm text-text-muted">
          Kompakte Übersicht — Karte aufklappen für Details und Ansprechpartner.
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
              setCreatingNew(true)
              setExpandedId(null)
              closeSupplierEditor()
              closeContactEditor()
              setSupplierForm(emptySupplierForm())
              setContactForm(emptySupplierContactForm())
            }}
          >
            Neuer Lieferant
          </button>
        </div>
      </section>

      {creatingNew && (
        <section className="askb-card p-5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-xs uppercase tracking-[0.24em] text-text-muted">Neuen Lieferanten anlegen</p>
            <button
              type="button"
              className="rounded border border-border-glow/60 px-3 py-1 text-[10px] uppercase tracking-[0.16em] text-text-muted hover:text-text-primary"
              onClick={() => {
                setCreatingNew(false)
                setSupplierForm(emptySupplierForm())
                setContactForm(emptySupplierContactForm())
              }}
            >
              Schließen
            </button>
          </div>
          <SupplierForm form={supplierForm} setForm={setSupplierForm} />
          <div className="mt-4">
            <SupplierContactEditor
              contactForm={contactForm}
              setContactForm={setContactForm}
              selectedContactId={null}
              onSave={saveNewSupplier}
              saveDisabled={!supplierHasMinimumData(supplierForm) || supplierSavePending || contactSavePending}
              saveLabel="Lieferant anlegen"
            />
          </div>
        </section>
      )}

      <section className="askb-card p-5">
        <p className="text-xs uppercase tracking-[0.24em] text-text-muted">Lieferanten ({rows.length})</p>
        <div className="mt-3 grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
          {rows.map((row) => {
            const contacts = contactsBySupplier.get(String(row.id)) || []
            const rowId = String(row.id)
            const expanded = expandedId === rowId
            return (
              <SupplierListCard
                key={row.id}
                row={row}
                contacts={contacts}
                expanded={expanded}
                onToggleExpand={() => toggleExpand(row.id)}
                onEditSupplier={() => openSupplierEditor(row)}
                onDeleteSupplier={() => setDeleteTarget({
                  kind: 'supplier',
                  id: rowId,
                  label: supplierDisplayName(row),
                })}
                onEditContact={(contact) => openContactEditor(row.id, contact)}
                onDeleteContact={(contact) => setDeleteTarget({
                  kind: 'supplierContact',
                  id: String(contact.id),
                  label: [contact.first_name, contact.last_name].filter(Boolean).join(' ').trim() || 'Ansprechpartner',
                })}
                onAddContact={() => openContactEditor(row.id, null)}
                editingSupplier={editingSupplierId === rowId}
                supplierForm={supplierForm}
                setSupplierForm={setSupplierForm}
                onSaveSupplier={saveSupplier}
                onCancelSupplierEdit={closeSupplierEditor}
                supplierSavePending={supplierSavePending}
                editingContact={editingContact?.supplierId === rowId ? editingContact : null}
                contactForm={contactForm}
                setContactForm={setContactForm}
                onSaveContact={saveContact}
                onCancelContactEdit={closeContactEditor}
                contactSavePending={contactSavePending}
                onOpenBankModal={() => setBankModalOwnerId(rowId)}
              />
            )
          })}
          {!rows.length && <p className="text-sm text-text-muted">Keine Lieferanten gefunden.</p>}
        </div>
      </section>

      {notice && <p className="text-xs text-text-muted">{notice}</p>}

      {bankModalOwnerId ? (
        <BankingAccountModal
          ownerKind="lieferant"
          ownerId={bankModalOwnerId}
          onClose={() => setBankModalOwnerId(null)}
        />
      ) : null}

      <ConfirmDeleteDialog
        open={Boolean(deleteTarget)}
        title={deleteDialogCopy.title}
        message={deleteDialogCopy.message}
        pending={deleteMutation.isPending}
        onCancel={() => setDeleteTarget(null)}
        onConfirm={() => {
          if (!deleteTarget) return
          deleteMutation.mutate({ kind: deleteTarget.kind, id: deleteTarget.id })
        }}
      />
    </div>
  )
}
