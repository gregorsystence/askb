import { EmailLink } from '../../components/EmailLink'
import { PencilIcon } from '../suppliers/PencilIcon'
import { TrashIcon } from '../suppliers/TrashIcon'
import { SupplierContactsTable } from '../suppliers/SupplierContactsTable'
import { FinanzamtContactEditor, FinanzamtForm } from './FinanzamtContactEditor'
import { finanzamtDisplayName, formatFinanzamtAddressLines } from './finanzamtContactForm'

export function FinanzamtListCard({
  row,
  contacts,
  expanded,
  onToggleExpand,
  onEditOffice,
  onDeleteOffice,
  onEditContact,
  onDeleteContact,
  onAddContact,
  editingOffice,
  officeForm,
  setOfficeForm,
  onSaveOffice,
  onCancelOfficeEdit,
  officeSavePending,
  editingContact,
  contactForm,
  setContactForm,
  onSaveContact,
  onCancelContactEdit,
  contactSavePending,
}) {
  const addressLines = formatFinanzamtAddressLines(row)

  return (
    <article className={`rounded border transition-colors ${expanded ? 'border-accent-soft/50 bg-accent-soft/5' : 'border-border-glow/40 bg-bg-base/20 hover:border-border-glow/60'}`}>
      <div
        className="cursor-pointer px-3 py-2"
        role="button"
        tabIndex={0}
        onClick={onToggleExpand}
        onKeyDown={(event) => {
          if (event.key === 'Enter' || event.key === ' ') {
            event.preventDefault()
            onToggleExpand()
          }
        }}
      >
        <div className="flex items-start justify-between gap-2">
          <p className="min-w-0 flex-1 text-sm font-medium text-text-primary">{finanzamtDisplayName(row)}</p>
          <span className="shrink-0 px-1 text-text-faint">{expanded ? '▾' : '▸'}</span>
        </div>
        <div className="mt-1 grid grid-cols-1 gap-2 text-xs text-text-muted sm:grid-cols-2">
          <div className="space-y-0.5">
            {addressLines.map((line) => (
              <p key={line}>{line}</p>
            ))}
          </div>
          <div className="space-y-0.5">
            <p>E-Mail: <EmailLink email={row.email} stopPropagation /></p>
            <p>Tel.: {row.phone || row.mobile_phone || '—'}</p>
            <p>Aktenzeichen: {row.file_reference || '—'}</p>
          </div>
        </div>
      </div>

      {expanded && (
        <div className="border-t border-border-glow/30 px-3 py-2 text-xs" onClick={(e) => e.stopPropagation()}>
          <div className="flex flex-wrap items-center justify-end gap-1 border-b border-border-glow/20 pb-2">
            <button type="button" className="inline-flex items-center gap-1 rounded border border-border-glow/60 px-2 py-1 text-[10px] uppercase tracking-[0.14em] text-text-muted hover:text-text-primary" onClick={onEditOffice}>
              <PencilIcon /> Bearbeiten
            </button>
            <button type="button" className="inline-flex items-center gap-1 rounded border border-danger/40 px-2 py-1 text-[10px] uppercase tracking-[0.14em] text-danger/80 hover:bg-danger/10 hover:text-danger" onClick={onDeleteOffice}>
              <TrashIcon /> Löschen
            </button>
          </div>

          {editingOffice && (
            <div className="mt-3 rounded border border-border-glow/40 bg-bg-base/20 p-3">
              <FinanzamtForm form={officeForm} setForm={setOfficeForm} />
              <div className="mt-4 flex flex-wrap gap-2">
                <button type="button" className="askb-button-primary px-4 py-2 text-xs uppercase tracking-[0.18em]" disabled={officeSavePending} onClick={onSaveOffice}>Speichern</button>
                <button type="button" className="rounded border border-border-glow px-4 py-2 text-xs uppercase tracking-[0.18em] text-text-muted" onClick={onCancelOfficeEdit}>Abbrechen</button>
              </div>
            </div>
          )}

          <div className="mt-3">
            <div className="mb-2 flex items-center justify-between gap-2">
              <p className="text-[10px] uppercase tracking-[0.18em] text-text-muted">Ansprechpartner</p>
              <button type="button" className="rounded border border-border-glow/60 px-2 py-1 text-[10px] uppercase tracking-[0.14em] text-text-muted hover:text-text-primary" onClick={onAddContact}>
                + Ansprechpartner
              </button>
            </div>
            <SupplierContactsTable
              contacts={contacts}
              onEditContact={onEditContact}
              onDeleteContact={onDeleteContact}
              editingContactId={editingContact?.contactId}
            />
            {editingContact && (
              <div className="mt-3">
                <FinanzamtContactEditor
                  contactForm={contactForm}
                  setContactForm={setContactForm}
                  selectedContactId={editingContact.contactId}
                  onNewContact={onAddContact}
                  onClose={onCancelContactEdit}
                  onSave={onSaveContact}
                  saveDisabled={contactSavePending}
                  saveLabel={editingContact.contactId ? 'Ansprechpartner speichern' : 'Ansprechpartner anlegen'}
                />
              </div>
            )}
          </div>
        </div>
      )}
    </article>
  )
}
