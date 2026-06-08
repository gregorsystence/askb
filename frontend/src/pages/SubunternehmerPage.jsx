import { useEffect, useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Card } from '../components/ui/Card'
import { EmailLink } from '../components/EmailLink'
import { PencilIcon } from '../features/suppliers/PencilIcon'
import { contractorContactsApi, contractorsApi, documentsApi } from '../lib/api'
import { ensurePdfBlob } from '../lib/blobUtils'
import { BankingAccountModal } from '../components/banking/BankingAccountModal'
import { EntityBanksTable } from '../components/banking/EntityBanksTable'
import { useBanksByOwner } from '../components/banking/useBanksByOwner'
import { ReclassifyDialog } from '../tools/reclassify/ReclassifyDialog'
import { imageeditorApi } from '../tools/imageeditor/imageeditorApi'

function StatusBadge({ active }) {
  return (
    <span
      className={[
        'inline-flex rounded px-2 py-0.5 text-[10px] uppercase tracking-[0.22em]',
        active
          ? 'border border-success/40 bg-success/15 text-success'
          : 'border border-danger/40 bg-danger/15 text-danger',
      ].join(' ')}
    >
      {active ? 'Aktiv' : 'Inaktiv'}
    </span>
  )
}

function formatDate(value) {
  if (!value) return '—'
  const d = new Date(value)
  if (Number.isNaN(d.getTime())) return value
  return d.toLocaleDateString('de-DE')
}

function contractsText(contractor) {
  const de = contractor.contractor_contract_nr_germany || '—'
  const pl = contractor.contractor_contract_nr_poland || '—'
  return `DE: ${de} | PL: ${pl}`
}

function docStatus(validUntil) {
  if (!validUntil) return 'ok'
  const d = new Date(validUntil)
  if (Number.isNaN(d.getTime())) return 'ok'
  const diff = Math.floor((d.getTime() - Date.now()) / 86400000)
  if (diff < 0) return 'expired'
  if (diff <= 30) return 'soon'
  return 'ok'
}

function docStatusClass(status) {
  if (status === 'expired') return 'border-danger/50 bg-danger/10 text-danger'
  if (status === 'soon') return 'border-warning/50 bg-warning/15 text-warning'
  return 'border-success/50 bg-success/10 text-success'
}

function docStatusText(status) {
  if (status === 'expired') return 'abgelaufen'
  if (status === 'soon') return 'bald ablaufend'
  return 'ok'
}

function readableError(error) {
  const detail = error?.response?.data?.detail
  if (Array.isArray(detail)) return detail.map((x) => x?.msg || JSON.stringify(x)).join(' | ')
  if (detail && typeof detail === 'object') return JSON.stringify(detail)
  if (detail) return String(detail)
  return error?.message || 'Unbekannter Fehler'
}

function contractorDisplayName(contractor) {
  const label = [contractor?.contractor_first_name, contractor?.contractor_name].filter(Boolean).join(' ')
  return label || '—'
}

const CONTRACTOR_EDIT_FIELDS = [
  { key: 'contractor_name', label: 'Nachname' },
  { key: 'contractor_first_name', label: 'Vorname' },
  { key: 'contractor_company', label: 'Firma' },
  { key: 'contractor_phone', label: 'Telefon' },
  { key: 'contractor_email', label: 'E-Mail' },
  { key: 'contractor_email_alt_1', label: 'E-Mail (Alt 1)' },
  { key: 'contractor_email_alt_2', label: 'E-Mail (Alt 2)' },
  { key: 'contractor_sstart', label: 'Start (YYYY-MM-DD)' },
  { key: 'contractor_street', label: 'Straße' },
  { key: 'contractor_house_number', label: 'Hausnummer' },
  { key: 'contractor_postal_code', label: 'PLZ' },
  { key: 'contractor_city', label: 'Ort' },
  { key: 'contractor_country', label: 'Land' },
  { key: 'contractor_contract_nr_germany', label: 'Vertragsnummer DE' },
  { key: 'contractor_contract_nr_poland', label: 'Vertragsnummer PL' },
  { key: 'contractor_tax_id_pl_nip', label: 'NIP' },
  { key: 'contractor_notes', label: 'Notizen' },
]

const INVOICE_DOCUMENT_TYPES = new Set(['subcontractor_invoice', 'supplier_invoice'])

const TIMESHEET_DOCUMENT_TYPES = new Set([
  'subcontractor_timesheet',
  'customer_timesheet',
  'internal_timesheet',
  'stundenzettel',
  'stundennachweis',
  'stundenabrechnung',
  'subunternehmer_stundenabrechnung',
])

function preferredDocumentName(doc) {
  return doc?.new_filename || doc?.original_filename || '—'
}

function normalizeContractorValue(field, value) {
  const trimmed = String(value ?? '').trim()
  if (!trimmed) return null
  if (field === 'contractor_email' || field === 'contractor_email_alt_1' || field === 'contractor_email_alt_2') {
    return trimmed.toLowerCase()
  }
  return trimmed
}

function computeCompletenessAmpel(certificates) {
  const required = (certificates || []).filter((c) => c.is_required)
  if (!required.length) return { level: 'unknown', label: '—' }
  if (required.some((c) => !c.present)) return { level: 'red', label: 'Dokumente fehlen' }
  return { level: 'green', label: 'Dokumente komplett' }
}

function computeExpiryAmpel(certificates) {
  const requiredPresent = (certificates || []).filter((c) => c.is_required && c.present)
  if (!requiredPresent.length) return { level: 'green', label: 'Kein Ablauf' }
  let hasExpired = false
  let hasSoon = false
  for (const c of requiredPresent) {
    if (!c.expiry_date) continue
    const st = docStatus(c.expiry_date)
    if (st === 'expired') hasExpired = true
    else if (st === 'soon') hasSoon = true
  }
  if (hasExpired) return { level: 'red', label: 'Dokumente abgelaufen' }
  if (hasSoon) return { level: 'yellow', label: 'Dokumente Verlängerung' }
  return { level: 'green', label: 'Kein Ablauf' }
}

function missingRequiredDocuments(certificates) {
  return (certificates || []).filter((c) => c.is_required && !c.present)
}

function certificateGapItems(certificates) {
  return (certificates || []).filter((c) => {
    if (!c.is_required) return false
    if (!c.present) return true
    if (c.expiry_date && docStatus(c.expiry_date) === 'expired') return true
    return false
  })
}

function ampelClass(level) {
  if (level === 'red') return 'bg-danger shadow-[0_0_14px_rgba(239,68,68,0.85)] ring-2 ring-danger/40'
  if (level === 'yellow') return 'bg-warning shadow-[0_0_14px_rgba(234,179,8,0.7)] ring-2 ring-warning/35'
  if (level === 'green') return 'bg-success shadow-[0_0_14px_rgba(34,197,94,0.75)] ring-2 ring-success/35'
  return 'bg-text-faint/50 ring-1 ring-border-glow/40'
}

function ampelCellClass(level) {
  if (level === 'red') return 'border-danger/55 bg-danger/15 text-danger'
  if (level === 'yellow') return 'border-warning/55 bg-warning/15 text-warning'
  if (level === 'green') return 'border-success/55 bg-success/15 text-success'
  return 'border-border-glow/45 bg-bg-base/25 text-text-muted'
}

function AmpelCell({ level, label, onClick, loading = false }) {
  if (loading) {
    return (
      <span className="inline-flex min-w-[178px] items-center gap-3 rounded-lg border-2 border-border-glow/45 bg-bg-base/25 px-3 py-2.5 text-xs text-text-muted">
        <span className="inline-block h-5 w-5 shrink-0 animate-pulse rounded-full bg-text-faint/40" />
        <span>Laden…</span>
      </span>
    )
  }
  const content = (
    <span className={`inline-flex min-w-[178px] items-center gap-3 rounded-lg border-2 px-3 py-2.5 shadow-md ${ampelCellClass(level)}`}>
      <span className={`inline-block h-5 w-5 shrink-0 rounded-full ${ampelClass(level)}`} />
      <span className="text-xs font-bold leading-tight">{label}</span>
    </span>
  )
  if (!onClick) return content
  return (
    <button
      type="button"
      title={label}
      className="text-left transition hover:brightness-110"
      onClick={onClick}
    >
      {content}
    </button>
  )
}

function TrashIcon() {
  return (
    <svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true">
      <path
        d="M6 7h12l-1 14H7L6 7zm3-3h6l1 2H8l1-2z"
        fill="currentColor"
      />
    </svg>
  )
}

function CertificateGapModal({ contractor, certificates, onClose }) {
  const gaps = certificateGapItems(certificates)
  const email = contractor.contractor_email || contractor.contractor_email_alt_1 || ''
  const contractorLabel = [contractor.contractor_first_name, contractor.contractor_name].filter(Boolean).join(' ')

  const requestMail = (cert) => {
    const subject = `Pflichtdokument fehlt: ${cert.document_type_label || cert.document_type_code}`
    const body = [
      `Guten Tag ${contractorLabel || ''},`,
      '',
      `bitte senden Sie uns das folgende Dokument:`,
      `- ${cert.document_type_label || cert.document_type_code}`,
      cert.present && cert.expiry_date ? `(abgelaufen am ${formatDate(cert.expiry_date)})` : '',
      '',
      'Vielen Dank.',
    ].filter(Boolean).join('\n')
    window.location.href = `mailto:${encodeURIComponent(email)}?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4" onClick={onClose}>
      <section
        className="askb-card max-h-[85vh] w-full max-w-xl overflow-auto p-5"
        onClick={(event) => event.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-3 border-b border-border-glow pb-3">
          <div>
            <p className="text-xs uppercase tracking-[0.24em] text-text-muted">Pflichtdokumente</p>
            <p className="mt-1 text-sm text-text-primary">{contractorLabel || 'Subunternehmer'}</p>
          </div>
          <button type="button" className="text-xs uppercase tracking-[0.16em] text-text-muted hover:text-text-primary" onClick={onClose}>
            Schließen
          </button>
        </div>
        {!gaps.length ? (
          <p className="mt-4 text-sm text-text-muted">Keine fehlenden oder abgelaufenen Pflichtdokumente.</p>
        ) : (
          <ul className="mt-4 space-y-3">
            {gaps.map((cert) => (
              <li key={cert.document_type_code} className="rounded border border-border-glow/50 bg-bg-base/30 p-3">
                <p className="text-sm text-text-primary">{cert.document_type_label || cert.document_type_code}</p>
                <p className="mt-1 text-xs text-text-muted">
                  {!cert.present ? 'Fehlt' : `Abgelaufen (${formatDate(cert.expiry_date)})`}
                </p>
                <div className="mt-3 flex flex-wrap gap-2">
                  <a
                    href="/inbox/email-import"
                    className="rounded border border-accent-soft/60 px-2 py-1 text-[10px] uppercase tracking-[0.16em] text-text-primary hover:bg-accent-soft/10"
                  >
                    Upload / Klassifizierung
                  </a>
                  {email ? (
                    <button
                      type="button"
                      className="rounded border border-border-glow/60 px-2 py-1 text-[10px] uppercase tracking-[0.16em] text-text-muted hover:text-text-primary"
                      onClick={() => requestMail(cert)}
                    >
                      E-Mail anfordern
                    </button>
                  ) : (
                    <span className="text-[10px] uppercase tracking-[0.16em] text-text-faint">Keine E-Mail hinterlegt</span>
                  )}
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  )
}

function ContractorPortraitBlock({ contractor, onNotice }) {
  const qc = useQueryClient()
  const [portraitSrc, setPortraitSrc] = useState('')

  useEffect(() => {
    let revoked = ''
    let active = true
    if (!contractor.contractor_photo_path) {
      setPortraitSrc('')
      return undefined
    }
    // Authenticated blob fetch (the portrait GET requires the Bearer token; a raw
    // <img src> would 401). updated_at busts the cache after a new upload.
    imageeditorApi
      .portraitBlobUrl(contractor.id, { t: contractor.updated_at || '' })
      .then((url) => {
        if (!active) {
          URL.revokeObjectURL(url)
          return
        }
        revoked = url
        setPortraitSrc(url)
      })
      .catch(() => setPortraitSrc(''))
    return () => {
      active = false
      if (revoked) URL.revokeObjectURL(revoked)
    }
  }, [contractor.id, contractor.contractor_photo_path, contractor.updated_at])

  return (
    <div className="mt-3 rounded border border-border-glow/40 bg-bg-base/20 p-2">
      <p className="mb-2 text-[9px] uppercase tracking-[0.16em] text-text-faint">Portrait</p>
      <div className="flex items-center gap-3">
        {portraitSrc ? (
          <img src={portraitSrc} alt="Portrait" className="h-24 w-16 rounded object-cover border border-border-glow" />
        ) : (
          <div className="flex h-24 w-16 items-center justify-center rounded border border-dashed border-border-glow text-[10px] text-text-muted">
            Kein Bild
          </div>
        )}
        <button
          type="button"
          className="rounded border border-border-glow px-2 py-1 text-xs"
          onClick={async () => {
            const { default: openCropPortrait } = await import('../tools/imageeditor/openCropPortrait.jsx')
            openCropPortrait({
              contractorId: contractor.id,
              onSaved: () => {
                onNotice?.('Portrait gespeichert')
                qc.invalidateQueries({ queryKey: ['contractors'] })
              },
            })
          }}
        >
          Bild hinzufügen / bearbeiten
        </button>
      </div>
    </div>
  )
}

function ContractorContactsPanel({ contractorId, onNotice }) {
  const qc = useQueryClient()
  const [editId, setEditId] = useState(null)
  const [editForm, setEditForm] = useState(null)
  const [showCreate, setShowCreate] = useState(false)
  const [createForm, setCreateForm] = useState({
    first_name: '',
    last_name: '',
    email: '',
    phone: '',
    position: '',
    notes: '',
    active: true,
  })

  const contactsQuery = useQuery({
    queryKey: ['contractor-contacts', contractorId],
    queryFn: () => contractorContactsApi.list({ contractor_id: contractorId }),
    enabled: Boolean(contractorId),
  })

  const createMutation = useMutation({
    mutationFn: (payload) => contractorContactsApi.create(payload),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['contractor-contacts', contractorId] })
      onNotice?.('Kontakt angelegt.')
      setShowCreate(false)
      setCreateForm({
        first_name: '',
        last_name: '',
        email: '',
        phone: '',
        position: '',
        notes: '',
        active: true,
      })
    },
    onError: (err) => onNotice?.(`Kontakt anlegen fehlgeschlagen: ${readableError(err)}`),
  })

  const updateMutation = useMutation({
    mutationFn: ({ id, payload }) => contractorContactsApi.update(id, payload),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['contractor-contacts', contractorId] })
      onNotice?.('Kontakt gespeichert.')
      setEditId(null)
      setEditForm(null)
    },
    onError: (err) => onNotice?.(`Kontakt speichern fehlgeschlagen: ${readableError(err)}`),
  })

  const deleteMutation = useMutation({
    mutationFn: (id) => contractorContactsApi.delete(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['contractor-contacts', contractorId] })
      onNotice?.('Kontakt gelöscht.')
      setEditId(null)
      setEditForm(null)
    },
    onError: (err) => onNotice?.(`Kontakt löschen fehlgeschlagen: ${readableError(err)}`),
  })

  const contacts = contactsQuery.data || []

  const renderContactField = (label, value, onChange) => (
    <label className="block">
      <span className="text-[9px] uppercase tracking-[0.1em] text-text-muted">{label}</span>
      <input
        className="askb-input mt-0.5 h-7 w-full py-1 text-xs"
        value={value}
        onClick={(event) => event.stopPropagation()}
        onChange={(event) => onChange(event.target.value)}
      />
    </label>
  )

  return (
    <div className="mt-3 border-t border-border-glow/40 pt-3">
      <div className="flex items-center justify-between gap-2">
        <p className="text-[9px] uppercase tracking-[0.16em] text-text-faint">
          Subunternehmerkontakte ({contacts.length})
        </p>
        <button
          type="button"
          className="rounded border border-border-glow/60 px-2 py-0.5 text-[9px] uppercase tracking-[0.12em] text-text-muted hover:text-text-primary"
          onClick={(event) => {
            event.stopPropagation()
            setShowCreate((prev) => !prev)
          }}
        >
          {showCreate ? 'Abbrechen' : '+ Kontakt'}
        </button>
      </div>

      {contactsQuery.isLoading && (
        <p className="mt-2 text-xs text-text-muted">Kontakte werden geladen…</p>
      )}
      {contactsQuery.isError && (
        <p className="mt-2 text-xs text-danger">{readableError(contactsQuery.error)}</p>
      )}

      {!contactsQuery.isLoading && !contacts.length && !showCreate && (
        <p className="mt-2 text-xs text-text-muted">Keine Kontakte vorhanden.</p>
      )}

      {contacts.length > 0 && (
        <div className="mt-2 overflow-x-auto rounded border border-border-glow/30">
          <table className="w-full text-xs">
            <thead className="bg-bg-base/40 text-[9px] uppercase tracking-[0.12em] text-text-muted">
              <tr>
                <th className="px-2 py-1 text-left">Name</th>
                <th className="px-2 py-1 text-left">Position</th>
                <th className="px-2 py-1 text-left">E-Mail</th>
                <th className="px-2 py-1 text-left">Telefon</th>
                <th className="px-2 py-1 text-right">Aktion</th>
              </tr>
            </thead>
            <tbody>
              {contacts.map((contact) => {
                const isEditing = editId === contact.id
                const name = [contact.first_name, contact.last_name].filter(Boolean).join(' ') || contact.last_name
                return (
                  <tr key={contact.id} className="border-t border-border-glow/20">
                    {isEditing && editForm ? (
                      <td colSpan={5} className="px-2 py-2">
                        <div className="grid gap-1.5 md:grid-cols-2">
                          {renderContactField('Vorname', editForm.first_name, (v) => setEditForm((p) => ({ ...p, first_name: v })))}
                          {renderContactField('Nachname', editForm.last_name, (v) => setEditForm((p) => ({ ...p, last_name: v })))}
                          {renderContactField('Position', editForm.position, (v) => setEditForm((p) => ({ ...p, position: v })))}
                          {renderContactField('E-Mail', editForm.email, (v) => setEditForm((p) => ({ ...p, email: v })))}
                          {renderContactField('Telefon', editForm.phone, (v) => setEditForm((p) => ({ ...p, phone: v })))}
                          {renderContactField('Notizen', editForm.notes, (v) => setEditForm((p) => ({ ...p, notes: v })))}
                        </div>
                        <div className="mt-2 flex gap-2">
                          <button
                            type="button"
                            className="rounded border border-accent-soft/60 px-2 py-0.5 text-[9px] uppercase tracking-[0.12em] text-text-primary"
                            disabled={!editForm.last_name?.trim() || updateMutation.isPending}
                            onClick={(event) => {
                              event.stopPropagation()
                              updateMutation.mutate({ id: contact.id, payload: editForm })
                            }}
                          >
                            Speichern
                          </button>
                          <button
                            type="button"
                            className="rounded border border-border-glow/60 px-2 py-0.5 text-[9px] uppercase tracking-[0.12em] text-text-muted"
                            onClick={(event) => {
                              event.stopPropagation()
                              setEditId(null)
                              setEditForm(null)
                            }}
                          >
                            Abbrechen
                          </button>
                        </div>
                      </td>
                    ) : (
                      <>
                        <td className="px-2 py-1 text-text-primary">{name}</td>
                        <td className="px-2 py-1 text-text-muted">{contact.position || '—'}</td>
                        <td className="px-2 py-1">
                          <EmailLink email={contact.email} className="text-xs" stopPropagation />
                        </td>
                        <td className="px-2 py-1 text-text-muted">{contact.phone || '—'}</td>
                        <td className="px-2 py-1">
                          <div className="flex justify-end gap-1">
                            <button
                              type="button"
                              className="rounded border border-border-glow/60 p-1 text-text-muted hover:text-text-primary"
                              aria-label="Kontakt bearbeiten"
                              onClick={(event) => {
                                event.stopPropagation()
                                setEditId(contact.id)
                                setEditForm({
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
                              <PencilIcon />
                            </button>
                            <button
                              type="button"
                              className="rounded border border-danger/40 p-1 text-danger/80 hover:text-danger"
                              aria-label="Kontakt löschen"
                              disabled={deleteMutation.isPending}
                              onClick={(event) => {
                                event.stopPropagation()
                                if (window.confirm(`Kontakt „${name}“ wirklich löschen?`)) {
                                  deleteMutation.mutate(contact.id)
                                }
                              }}
                            >
                              <TrashIcon />
                            </button>
                          </div>
                        </td>
                      </>
                    )}
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}

      {showCreate && (
        <div className="mt-2 rounded border border-border-glow/40 bg-bg-base/20 p-2">
          <div className="grid gap-1.5 md:grid-cols-2">
            {renderContactField('Vorname', createForm.first_name, (v) => setCreateForm((p) => ({ ...p, first_name: v })))}
            {renderContactField('Nachname', createForm.last_name, (v) => setCreateForm((p) => ({ ...p, last_name: v })))}
            {renderContactField('Position', createForm.position, (v) => setCreateForm((p) => ({ ...p, position: v })))}
            {renderContactField('E-Mail', createForm.email, (v) => setCreateForm((p) => ({ ...p, email: v })))}
            {renderContactField('Telefon', createForm.phone, (v) => setCreateForm((p) => ({ ...p, phone: v })))}
            {renderContactField('Notizen', createForm.notes, (v) => setCreateForm((p) => ({ ...p, notes: v })))}
          </div>
          <button
            type="button"
            className="mt-2 rounded border border-accent-soft/60 px-2 py-0.5 text-[9px] uppercase tracking-[0.12em] text-text-primary"
            disabled={!createForm.last_name.trim() || createMutation.isPending}
            onClick={(event) => {
              event.stopPropagation()
              createMutation.mutate({
                contractor_id: contractorId,
                ...createForm,
                last_name: createForm.last_name.trim(),
              })
            }}
          >
            Kontakt anlegen
          </button>
        </div>
      )}
    </div>
  )
}

function InlineDocumentViewer({ documentId }) {
  const [blobUrl, setBlobUrl] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    if (!documentId) {
      setBlobUrl((prev) => {
        if (prev) URL.revokeObjectURL(prev)
        return ''
      })
      setError('')
      setLoading(false)
      return undefined
    }

    let cancelled = false
    setLoading(true)
    setError('')
    const load = async () => {
      try {
        const result = await documentsApi.fileBlob(documentId)
        if (cancelled) return
        const nextUrl = URL.createObjectURL(ensurePdfBlob(result.blob, { contentType: result.contentType }))
        setBlobUrl((prev) => {
          if (prev) URL.revokeObjectURL(prev)
          return nextUrl
        })
      } catch (err) {
        if (!cancelled) setError(readableError(err))
      } finally {
        if (!cancelled) setLoading(false)
      }
    }
    load()
    return () => {
      cancelled = true
      setBlobUrl((prev) => {
        if (prev) URL.revokeObjectURL(prev)
        return ''
      })
    }
  }, [documentId])

  if (!documentId) return <p className="text-xs text-text-muted">Kein Dokument ausgewählt.</p>
  if (loading) return <p className="text-xs text-text-muted">Dokument wird geladen…</p>
  if (error) return <p className="text-xs text-danger">Viewer-Fehler: {error}</p>
  if (!blobUrl) return <p className="text-xs text-text-muted">Keine Vorschau verfügbar.</p>
  return (
    <iframe
      title={`contractor-inline-viewer-${documentId}`}
      src={blobUrl}
      className="h-[460px] w-full bg-white"
    />
  )
}

export function SubunternehmerPage() {
  const qc = useQueryClient()
  const { data, isLoading, isError, error } = useQuery({
    queryKey: ['contractors'],
    queryFn: contractorsApi.list,
  })
  const certStatusQuery = useQuery({
    queryKey: ['contractor-certificate-status'],
    queryFn: documentsApi.certificateStatus,
  })
  const docTypesQuery = useQuery({
    queryKey: ['documents-types-sub-list'],
    queryFn: documentsApi.documentTypes,
  })
  const banksQuery = useBanksByOwner('subunternehmer')
  const [openRows, setOpenRows] = useState({})
  const [createModalOpen, setCreateModalOpen] = useState(false)
  const [gapModalContractor, setGapModalContractor] = useState(null)
  const [bankModalContractorId, setBankModalContractorId] = useState(null)
  const [filters, setFilters] = useState({
    lastName: '',
    firstName: '',
    phone: '',
    email: '',
    status: 'all',
  })
  const [notice, setNotice] = useState('')
  const saveContractorFieldMutation = useMutation({
    mutationFn: ({ contractorId, payload }) => contractorsApi.update(contractorId, payload),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['contractors'] })
      setNotice('Subunternehmer-Feld gespeichert.')
    },
  })

  const toggleActiveMutation = useMutation({
    mutationFn: ({ row, active }) => contractorsApi.update(row.id, { contractor_active: active }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['contractors'] })
      setNotice('Aktiv-Status gespeichert.')
    },
    onError: (err) => setNotice(`Status-Update fehlgeschlagen: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`),
  })

  const filteredRows = useMemo(() => {
    const rows = data ?? []
    // ASCII-fold so a filter like "gorecki" matches stored "GÓRECKI" (diacritics).
    const fold = (value) =>
      String(value || '')
        .normalize('NFKD')
        .replace(/[\u0300-\u036f]/g, '')
        .toLowerCase()
    return rows.filter((c) => {
      const statusOk =
        filters.status === 'all' ||
        (filters.status === 'active' && c.contractor_active) ||
        (filters.status === 'inactive' && !c.contractor_active)

      const lastNameFilter = fold(filters.lastName.trim())
      const firstNameFilter = fold(filters.firstName.trim())
      // Last-name filter also matches the company field: legal names are often stored only there.
      const lastNameOk =
        !lastNameFilter ||
        fold(c.contractor_name).includes(lastNameFilter) ||
        fold(c.contractor_company).includes(lastNameFilter)
      const firstNameOk =
        !firstNameFilter || fold(c.contractor_first_name).includes(firstNameFilter)
      const phoneOk = fold(c.contractor_phone).includes(fold(filters.phone.trim()))
      const emailOk = fold(c.contractor_email).includes(fold(filters.email.trim()))

      return statusOk && lastNameOk && firstNameOk && phoneOk && emailOk
    })
  }, [data, filters])

  const docTypeMap = useMemo(() => {
    const map = new Map()
    for (const row of docTypesQuery.data || []) map.set(String(row.id), row)
    return map
  }, [docTypesQuery.data])

  const certStatusByContractor = useMemo(() => {
    const map = new Map()
    for (const row of certStatusQuery.data || []) {
      map.set(String(row.contractor_id), row.certificates || [])
    }
    return map
  }, [certStatusQuery.data])

  const gapModalCertificates = gapModalContractor
    ? certStatusByContractor.get(String(gapModalContractor.id)) || []
    : []

  const updateFilter = (key, value) => {
    setFilters((prev) => ({ ...prev, [key]: value }))
  }

  const toggleRow = (id) => {
    setOpenRows((prev) => ({ ...prev, [id]: !prev[id] }))
  }

  const saveField = async (contractorId, field, value) => {
    const payload = { [field]: normalizeContractorValue(field, value) }
    return saveContractorFieldMutation.mutateAsync({ contractorId, payload })
  }

  return (
    <div className="flex flex-col gap-6">
      <header className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_auto] xl:items-end">
        <div>
          <p className="text-xs uppercase tracking-[0.32em] text-text-muted">Subunternehmer</p>
          <h1 className="mt-2 font-display text-3xl tracking-[0.16em] uppercase">
            Liste
          </h1>
          <p className="mt-2 text-sm text-text-muted">
            Aufklappbare Uebersicht mit Stammdaten und Scheinen (Rechnungen siehe Rechnungsliste).
          </p>
        </div>
        <button
          type="button"
          className="askb-button-primary self-start px-4 py-2 text-xs uppercase tracking-[0.18em] xl:self-end"
          onClick={() => setCreateModalOpen(true)}
        >
          Neuer Subunternehmer
        </button>
      </header>

      {notice && (
        <p className="rounded border border-border-glow/40 bg-bg-elev/30 px-3 py-2 text-xs text-text-muted">
          {notice}
        </p>
      )}

      {certStatusQuery.isError && (
        <p className="rounded border border-danger/40 bg-danger/10 px-3 py-2 text-xs text-danger">
          Pflichtdokument-Status konnte nicht geladen werden: {readableError(certStatusQuery.error)}
        </p>
      )}

      {isLoading && (
        <Card title="Laedt Daten...">
          <p className="text-sm text-text-muted">Subunternehmer werden geladen.</p>
        </Card>
      )}

      {isError && (
        <Card title="Fehler beim Laden">
          <p className="text-sm text-danger">
            {readableError(error)}
          </p>
        </Card>
      )}

      {!isLoading && !isError && (
        <>
          <div className="text-xs uppercase tracking-[0.2em] text-text-muted">
            Treffer: {filteredRows.length} / {data?.length ?? 0}
          </div>

          <section className="askb-card p-0">
            <div className="overflow-x-auto">
              <table className="min-w-[1280px] w-full border-collapse text-sm">
                <thead className="bg-bg-elev/60 text-text-muted">
                  <tr className="border-b border-border-glow text-[10px] uppercase tracking-[0.22em]">
                    <th className="px-3 py-2 text-left">Vorname Nachname</th>
                    <th className="px-3 py-2 text-left">Telefon</th>
                    <th className="px-3 py-2 text-left">E-Mail</th>
                    <th className="px-3 py-2 text-left">Start</th>
                    <th className="px-3 py-2 text-left">Vertragsnummern</th>
                    <th className="sticky right-[320px] z-10 bg-bg-elev/95 px-3 py-2 text-left backdrop-blur-sm">Dokumente</th>
                    <th className="sticky right-[130px] z-10 bg-bg-elev/95 px-3 py-2 text-left backdrop-blur-sm">Ablauf</th>
                    <th className="sticky right-0 z-10 bg-bg-elev/95 px-3 py-2 text-left backdrop-blur-sm">Status</th>
                  </tr>
                  <tr className="border-b border-border-glow bg-bg-base/40">
                    <th className="px-2 py-2">
                      <div className="grid grid-cols-2 gap-1.5">
                        <input
                          className="askb-input py-1.5 text-xs"
                          value={filters.firstName}
                          onChange={(e) => updateFilter('firstName', e.target.value)}
                          placeholder="Vorname"
                        />
                        <input
                          className="askb-input py-1.5 text-xs"
                          value={filters.lastName}
                          onChange={(e) => updateFilter('lastName', e.target.value)}
                          placeholder="Nachname"
                        />
                      </div>
                    </th>
                    <th className="px-2 py-2">
                      <input
                        className="askb-input py-1.5 text-xs"
                        value={filters.phone}
                        onChange={(e) => updateFilter('phone', e.target.value)}
                        placeholder="Filter Telefon"
                      />
                    </th>
                    <th className="px-2 py-2">
                      <input
                        className="askb-input py-1.5 text-xs"
                        value={filters.email}
                        onChange={(e) => updateFilter('email', e.target.value)}
                        placeholder="Filter E-Mail"
                      />
                    </th>
                    <th className="px-2 py-2" />
                    <th className="px-2 py-2" />
                    <th className="px-2 py-2" />
                    <th className="px-2 py-2" />
                    <th className="px-2 py-2">
                      <select
                        className="askb-input py-1.5 text-xs"
                        value={filters.status}
                        onChange={(e) => updateFilter('status', e.target.value)}
                      >
                        <option value="all">Alle</option>
                        <option value="active">Aktiv</option>
                        <option value="inactive">Inaktiv</option>
                      </select>
                    </th>
                  </tr>
                </thead>

                <tbody>
                  {filteredRows.map((item) => {
                    const isOpen = !!openRows[item.id]
                    const certificates = certStatusByContractor.get(String(item.id)) || []
                    const certLoading = certStatusQuery.isLoading
                    const completenessAmpel = certLoading
                      ? { level: 'unknown', label: 'Laden…' }
                      : computeCompletenessAmpel(certificates)
                    const expiryAmpel = certLoading
                      ? { level: 'unknown', label: 'Laden…' }
                      : computeExpiryAmpel(certificates)
                    return (
                      <FragmentRows
                        key={item.id}
                        contractor={item}
                        isOpen={isOpen}
                        certificates={certificates}
                        certLoading={certLoading}
                        completenessAmpel={completenessAmpel}
                        expiryAmpel={expiryAmpel}
                        onOpenGapModal={() => setGapModalContractor(item)}
                        onNotice={setNotice}
                        onToggle={() => toggleRow(item.id)}
                        onToggleActive={(active) => toggleActiveMutation.mutate({ row: item, active })}
                        activeSaving={toggleActiveMutation.isPending}
                        onSaveField={saveField}
                        docTypeMap={docTypeMap}
                        contractorBanks={banksQuery.byOwnerId.get(String(item.id)) || []}
                        banksLoading={banksQuery.isLoading}
                        onOpenBankModal={() => setBankModalContractorId(item.id)}
                      />
                    )
                  })}
                </tbody>
              </table>
            </div>
          </section>

          {filteredRows.length === 0 && (
            <Card title="Keine Eintraege">
              <p className="text-sm text-text-muted">Keine Subunternehmer fuer den Filter gefunden.</p>
            </Card>
          )}

          {bankModalContractorId && (
            <BankingAccountModal
              ownerKind="subunternehmer"
              ownerId={bankModalContractorId}
              onClose={() => setBankModalContractorId(null)}
              onSaved={() => {
                qc.invalidateQueries({ queryKey: ['banking-accounts', 'subunternehmer'] })
                setNotice('Bankverbindung gespeichert.')
              }}
            />
          )}

          {gapModalContractor && (
            <CertificateGapModal
              contractor={gapModalContractor}
              certificates={gapModalCertificates}
              onClose={() => setGapModalContractor(null)}
            />
          )}

          {createModalOpen && (
            <CreateContractorModal
              onClose={() => setCreateModalOpen(false)}
              onNotice={setNotice}
              onCreated={(id) => {
                setCreateModalOpen(false)
                if (id) setOpenRows((prev) => ({ ...prev, [id]: true }))
              }}
            />
          )}
        </>
      )}
    </div>
  )

}

function CreateContractorForm({ onCreated, onNotice }) {
  const qc = useQueryClient()
  const emptyValues = useMemo(() => {
    const values = { contractor_active: true }
    for (const field of CONTRACTOR_EDIT_FIELDS) values[field.key] = ''
    return values
  }, [])
  const [values, setValues] = useState(emptyValues)
  const createMutation = useMutation({
    mutationFn: (payload) => contractorsApi.create(payload),
    onSuccess: (row) => {
      qc.invalidateQueries({ queryKey: ['contractors'] })
      setValues(emptyValues)
      onNotice('Subunternehmer angelegt.')
      onCreated?.(row?.id)
    },
    onError: (err) => onNotice(`Anlegen fehlgeschlagen: ${readableError(err)}`),
  })

  return (
    <div className="grid gap-2">
      {CONTRACTOR_EDIT_FIELDS.map((field) => (
        <label key={field.key} className="flex flex-col gap-1">
          <span className="text-[9px] uppercase tracking-[0.1em] text-text-muted">{field.label}</span>
          <input
            className="askb-input py-1.5 text-xs"
            value={values[field.key] || ''}
            onChange={(e) => setValues((prev) => ({ ...prev, [field.key]: e.target.value }))}
          />
        </label>
      ))}
      <label className="inline-flex items-center gap-2 text-xs text-text-primary">
        <input
          type="checkbox"
          className="accent-accent-soft"
          checked={Boolean(values.contractor_active)}
          onChange={(e) => setValues((prev) => ({ ...prev, contractor_active: e.target.checked }))}
        />
        Aktiv
      </label>
      <button
        type="button"
        className="askb-button-primary px-3 py-2 text-xs uppercase tracking-[0.16em]"
        disabled={createMutation.isPending || !String(values.contractor_name || '').trim()}
        onClick={() => {
          const payload = { contractor_active: Boolean(values.contractor_active) }
          for (const field of CONTRACTOR_EDIT_FIELDS) {
            const raw = String(values[field.key] || '').trim()
            payload[field.key] = normalizeContractorValue(field.key, raw || null)
          }
          createMutation.mutate(payload)
        }}
      >
        {createMutation.isPending ? 'Speichert…' : 'Speichern'}
      </button>
    </div>
  )
}

function CreateContractorModal({ onClose, onCreated, onNotice }) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4" onClick={onClose}>
      <section
        className="askb-card max-h-[85vh] w-full max-w-lg overflow-auto p-5"
        onClick={(event) => event.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-3 border-b border-border-glow pb-3">
          <div>
            <p className="text-xs uppercase tracking-[0.24em] text-text-muted">Neuer Subunternehmer</p>
            <p className="mt-1 text-sm text-text-primary">Stammdaten anlegen</p>
          </div>
          <button
            type="button"
            className="text-xs uppercase tracking-[0.16em] text-text-muted hover:text-text-primary"
            onClick={onClose}
          >
            Schließen
          </button>
        </div>
        <div className="mt-4">
          <CreateContractorForm onCreated={onCreated} onNotice={onNotice} />
        </div>
        <div className="mt-4 flex justify-end">
          <button
            type="button"
            className="rounded border border-border-glow/60 px-4 py-2 text-xs uppercase tracking-[0.16em] text-text-muted hover:text-text-primary"
            onClick={onClose}
          >
            Abbrechen
          </button>
        </div>
      </section>
    </div>
  )
}

function FragmentRows({
  contractor,
  isOpen,
  certificates,
  certLoading = false,
  completenessAmpel,
  expiryAmpel,
  onOpenGapModal,
  onNotice,
  onToggle,
  onToggleActive,
  activeSaving,
  onSaveField,
  docTypeMap,
  contractorBanks = [],
  banksLoading = false,
  onOpenBankModal,
}) {
  const docsQuery = useQuery({
    queryKey: ['contractor-docs', contractor.id],
    queryFn: () => documentsApi.list({
      contractor_id: contractor.id,
      limit: 500,
      storage_data_table: 'documents',
    }),
    enabled: isOpen,
  })
  const contractorDocs = docsQuery.data || []
  const missingDocs = useMemo(() => missingRequiredDocuments(certificates), [certificates])
  const [fieldState, setFieldState] = useState({})
  const [selectedDocId, setSelectedDocId] = useState(null)
  const [reclassifyDoc, setReclassifyDoc] = useState(null)

  const scheineDocs = useMemo(
    () => contractorDocs.filter((doc) => {
      const code = docTypeMap.get(String(doc.document_type_id))?.code
      return !INVOICE_DOCUMENT_TYPES.has(code) && !TIMESHEET_DOCUMENT_TYPES.has(code)
    }),
    [contractorDocs, docTypeMap],
  )

  const effectiveSelectedDocId = selectedDocId && scheineDocs.some((row) => row.id === selectedDocId)
    ? selectedDocId
    : (scheineDocs[0]?.id || null)

  const currentDocName = useMemo(() => {
    const doc = scheineDocs.find((row) => row.id === effectiveSelectedDocId)
    return preferredDocumentName(doc)
  }, [scheineDocs, effectiveSelectedDocId])

  const setFieldMode = (key, patch) => {
    setFieldState((prev) => ({ ...prev, [key]: { ...(prev[key] || {}), ...patch } }))
  }

  const enterEdit = (field) => {
    if (activeSaving) return
    setFieldMode(field, {
      mode: 'edit',
      draft: contractor[field] == null ? '' : String(contractor[field]),
      error: '',
    })
  }

  const cancelEdit = (field) => {
    setFieldMode(field, { mode: 'view', draft: '', error: '' })
  }

  const saveField = async (field) => {
    const state = fieldState[field] || {}
    const draft = state.draft ?? (contractor[field] == null ? '' : String(contractor[field]))
    setFieldMode(field, { mode: 'saving', error: '' })
    try {
      await onSaveField(contractor.id, field, draft)
      setFieldMode(field, { mode: 'saved', error: '' })
      window.setTimeout(() => {
        setFieldMode(field, { mode: 'view', error: '' })
      }, 1200)
    } catch (err) {
      setFieldMode(field, { mode: 'error', error: readableError(err) })
    }
  }

  const renderEditableField = (field) => {
    const state = fieldState[field.key] || { mode: 'view', draft: '', error: '' }
    const displayValue = contractor[field.key] == null || contractor[field.key] === '' ? '—' : String(contractor[field.key])
    const isEditing = state.mode === 'edit' || state.mode === 'error'
    const isSaving = state.mode === 'saving'
    return (
      <div key={field.key} className="rounded border border-border-glow/30 bg-bg-base/15 px-1.5 py-1">
        <p className="text-[9px] uppercase tracking-[0.1em] text-text-muted">{field.label}</p>
        {isEditing ? (
          <>
            <input
              className="askb-input mt-0.5 h-7 w-full py-1 text-xs"
              autoFocus
              value={state.draft ?? ''}
              disabled={isSaving}
              onClick={(event) => event.stopPropagation()}
              onChange={(event) => setFieldMode(field.key, { draft: event.target.value })}
              onKeyDown={(event) => {
                event.stopPropagation()
                if (event.key === 'Enter') {
                  event.preventDefault()
                  saveField(field.key)
                }
                if (event.key === 'Escape') {
                  event.preventDefault()
                  cancelEdit(field.key)
                }
              }}
            />
            {state.error && <p className="mt-0.5 text-[10px] text-danger">{state.error}</p>}
          </>
        ) : field.key === 'contractor_email' || field.key === 'contractor_email_alt_1' || field.key === 'contractor_email_alt_2' ? (
          <button
            type="button"
            className="mt-0.5 w-full text-left text-xs text-text-primary hover:text-accent-soft"
            onClick={(event) => {
              event.stopPropagation()
              enterEdit(field.key)
            }}
          >
            <EmailLink email={contractor[field.key]} className="text-xs" />
          </button>
        ) : (
          <button
            type="button"
            className="mt-0.5 w-full text-left text-xs text-text-primary hover:text-accent-soft"
            onClick={(event) => {
              event.stopPropagation()
              enterEdit(field.key)
            }}
          >
            {displayValue}
          </button>
        )}
        {(isSaving || state.mode === 'saved' || state.mode === 'error') && (
          <p className="mt-0.5 text-[9px] uppercase tracking-[0.1em] text-text-faint">
            {isSaving ? 'saving' : state.mode === 'saved' ? 'saved' : 'error'}
          </p>
        )}
      </div>
    )
  }

  return (
    <>
      <tr
        className="cursor-pointer border-b border-border-glow/50 hover:bg-bg-elev/30"
        onClick={onToggle}
      >
        <td className="px-3 py-2 text-text-primary">{contractorDisplayName(contractor)}</td>
        <td className="px-3 py-2 text-text-primary">{contractor.contractor_phone || '—'}</td>
        <td className="px-3 py-2">
          <EmailLink email={contractor.contractor_email} stopPropagation />
        </td>
        <td className="px-3 py-2 text-text-primary">{formatDate(contractor.contractor_sstart)}</td>
        <td className="px-3 py-2 text-text-primary">{contractsText(contractor)}</td>
        <td className="sticky right-[320px] z-10 bg-bg-elev/30 px-3 py-2 backdrop-blur-sm" onClick={(event) => event.stopPropagation()}>
          <AmpelCell
            level={completenessAmpel.level}
            label={completenessAmpel.label}
            loading={certLoading}
            onClick={onOpenGapModal}
          />
        </td>
        <td className="sticky right-[130px] z-10 bg-bg-elev/30 px-3 py-2 backdrop-blur-sm" onClick={(event) => event.stopPropagation()}>
          <AmpelCell
            level={expiryAmpel.level}
            label={expiryAmpel.label}
            loading={certLoading}
            onClick={onOpenGapModal}
          />
        </td>
        <td className="sticky right-0 z-10 bg-bg-elev/30 px-3 py-2 backdrop-blur-sm">
          <label
            className="inline-flex items-center gap-2 text-xs text-text-primary"
            onClick={(event) => event.stopPropagation()}
          >
            <input
              type="checkbox"
              className="accent-accent-soft"
              checked={Boolean(contractor.contractor_active)}
              disabled={activeSaving}
              onChange={(event) => onToggleActive(event.target.checked)}
            />
            <StatusBadge active={contractor.contractor_active} />
          </label>
        </td>
      </tr>

      {isOpen && (
        <tr className="border-b border-border-glow/50 bg-bg-elev/30">
          <td colSpan={8} className="px-3 py-3">
            <div className="grid gap-4 xl:grid-cols-[52%_48%]">
              <div className="rounded border border-border-glow bg-bg-base/30 p-2.5">
                <p className="text-[9px] uppercase tracking-[0.16em] text-text-faint">Scheine & Nachweise</p>
                {docsQuery.isLoading && (
                  <p className="mt-1.5 text-xs text-text-muted">Dokumente werden geladen…</p>
                )}
                {docsQuery.isError && (
                  <p className="mt-1.5 text-xs text-danger">
                    {readableError(docsQuery.error)}
                  </p>
                )}
                <div className="mt-1.5 space-y-2">
                  <div>
                    <p className="text-[9px] uppercase tracking-[0.1em] text-text-muted">
                      Fehlende Dokumente ({missingDocs.length})
                    </p>
                    {!missingDocs.length ? (
                      <p className="mt-1 text-xs text-text-muted">Keine fehlenden Pflichtdokumente.</p>
                    ) : (
                      <div className="mt-1 max-h-28 overflow-auto rounded border border-danger/30 bg-danger/5">
                        <table className="w-full text-xs">
                          <tbody>
                            {missingDocs.map((cert) => (
                              <tr key={cert.document_type_code} className="border-t border-danger/20 first:border-t-0">
                                <td className="px-2 py-1 text-text-primary">
                                  {cert.document_type_label || cert.document_type_code}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </div>
                  <div>
                    <p className="text-[10px] uppercase tracking-[0.12em] text-text-muted">
                      Scheine ({scheineDocs.length})
                    </p>
                    {!scheineDocs.length ? (
                      <p className="mt-1 text-xs text-text-muted">Keine Scheine vorhanden.</p>
                    ) : (
                      <div className="mt-1 max-h-36 overflow-auto rounded border border-border-glow/30">
                        <table className="w-full text-xs">
                          <tbody>
                            {scheineDocs.map((doc) => {
                              const status = docStatus(doc.valid_until)
                              const type = docTypeMap.get(String(doc.document_type_id))
                              return (
                                <tr key={doc.id} className="border-t border-border-glow/20">
                                  <td className="px-2 py-1 text-text-primary">{preferredDocumentName(doc)}</td>
                                  <td className="px-2 py-1 text-text-muted">{type?.label_de || type?.code || '—'}</td>
                                  <td className="px-2 py-1">
                                    <span
                                      className={`inline-flex rounded border px-2 py-0.5 text-[10px] uppercase tracking-[0.12em] ${docStatusClass(status)}`}
                                    >
                                      {docStatusText(status)}
                                    </span>
                                  </td>
                                  <td className="px-2 py-1">
                                    <button
                                      type="button"
                                      className="rounded border border-accent-soft/60 px-2 py-1 text-[10px] uppercase tracking-[0.16em] text-text-primary hover:bg-accent-soft/10"
                                      onClick={(event) => {
                                        event.stopPropagation()
                                        setSelectedDocId(doc.id)
                                      }}
                                    >
                                      Viewer
                                    </button>
                                    <button
                                      type="button"
                                      className="ml-1 rounded border border-border-glow/60 px-2 py-1 text-[10px] uppercase tracking-[0.16em] text-text-muted hover:text-text-primary"
                                      onClick={(event) => {
                                        event.stopPropagation()
                                        setReclassifyDoc(doc)
                                      }}
                                    >
                                      Neuklassifizieren
                                    </button>
                                  </td>
                                </tr>
                              )
                            })}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </div>
                </div>
                <div className="mt-3 rounded border border-border-glow/40 bg-bg-base/20 p-2">
                  {!effectiveSelectedDocId ? (
                    <p className="text-xs text-text-muted">Kein Schein ausgewählt.</p>
                  ) : (
                    <>
                      <p className="mb-2 text-xs text-text-muted">{currentDocName}</p>
                      <InlineDocumentViewer documentId={effectiveSelectedDocId} />
                    </>
                  )}
                </div>
              </div>

              <div className="rounded border border-border-glow bg-bg-base/30 p-2.5">
                <p className="mb-1.5 text-[9px] uppercase tracking-[0.16em] text-text-faint">
                  Stammdaten (Klick zum Bearbeiten)
                </p>
                <div className="grid gap-1 md:grid-cols-3">
                  {CONTRACTOR_EDIT_FIELDS.map((field) => renderEditableField(field))}
                </div>
                <div className="mt-3">
                  <p className="text-[10px] uppercase tracking-[0.18em] text-text-muted">Bankverbindungen</p>
                  {banksLoading && isOpen ? (
                    <p className="mt-1 text-xs text-text-muted">Bankverbindungen werden geladen…</p>
                  ) : (
                    <EntityBanksTable banks={contractorBanks} />
                  )}
                </div>
                {onOpenBankModal ? (
                  <button
                    type="button"
                    className="mt-3 rounded border border-accent-soft/60 px-3 py-1 text-[10px] uppercase tracking-[0.16em] text-text-primary"
                    onClick={(event) => {
                      event.stopPropagation()
                      onOpenBankModal()
                    }}
                  >
                    Bankverbindung hinzufügen
                  </button>
                ) : null}
                <ContractorContactsPanel contractorId={contractor.id} onNotice={onNotice} />
                <ContractorPortraitBlock contractor={contractor} onNotice={onNotice} />
              </div>
            </div>
          </td>
        </tr>
      )}

      <ReclassifyDialog
        open={Boolean(reclassifyDoc)}
        onClose={() => setReclassifyDoc(null)}
        scope="committed-document"
        targetId={reclassifyDoc?.id || ''}
        initialDocumentTypeCode={docTypeMap.get(String(reclassifyDoc?.document_type_id || ''))?.code || ''}
        initialEntityKind="subunternehmer"
        initialPrematchEntityId={contractor.id}
        initialPrematchLabel={[contractor.contractor_first_name, contractor.contractor_name].filter(Boolean).join(' ')}
        onApplied={() => docsQuery.refetch()}
      />
    </>
  )
}
