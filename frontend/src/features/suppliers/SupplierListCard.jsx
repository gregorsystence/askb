import { EmailLink } from '../../components/EmailLink'
import { PencilIcon } from './PencilIcon'
import { TrashIcon } from './TrashIcon'
import { SupplierContactEditor, SupplierForm } from './SupplierContactEditor'
import { SupplierContactsTable } from './SupplierContactsTable'
import { formatSupplierAddressLines, supplierDisplayName } from './supplierContactForm'

export function SupplierListCard({
  row,
  contacts,
  expanded,
  onToggleExpand,
  onEditSupplier,
  onDeleteSupplier,
  onEditContact,
  onDeleteContact,
  onAddContact,
  editingSupplier,
  supplierForm,
  setSupplierForm,
  onSaveSupplier,
  onCancelSupplierEdit,
  supplierSavePending,
  editingContact,
  contactForm,
  setContactForm,
  onSaveContact,
  onCancelContactEdit,
  contactSavePending,
  onOpenBankModal,
}) {
  const isEditingSupplier = editingSupplier
  const isEditingContact = Boolean(editingContact)
  const addressLines = formatSupplierAddressLines(row)

  return (
    <article
      className={`rounded border transition-colors ${expanded ? 'border-accent-soft/50 bg-accent-soft/5' : 'border-border-glow/40 bg-bg-base/20 hover:border-border-glow/60'}`}
    >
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
          <p className="min-w-0 flex-1 text-sm font-medium text-text-primary">
            {supplierDisplayName(row)}
          </p>
          <span className="shrink-0 px-1 text-text-faint">{expanded ? '▾' : '▸'}</span>
        </div>
        <div className="mt-1 grid grid-cols-1 gap-2 text-xs text-text-muted sm:grid-cols-2">
          <div className="space-y-0.5">
            {addressLines.map((line) => (
              <p key={line}>{line}</p>
            ))}
          </div>
          <div className="space-y-0.5">
            <p>
              E-Mail: <EmailLink email={row.email} stopPropagation />
            </p>
            <p>Tel.: {row.phone || row.mobile_phone || '—'}</p>
            <p>Kundennummer: {row.kundennummer || '—'}</p>
          </div>
        </div>
      </div>

      {expanded && (
        <div className="border-t border-border-glow/30 px-3 py-2 text-xs" onClick={(event) => event.stopPropagation()}>
          <div className="flex flex-wrap items-center justify-end gap-1 border-b border-border-glow/20 pb-2">
            <button
              type="button"
              className="inline-flex items-center gap-1 rounded border border-border-glow/60 px-2 py-1 text-[10px] uppercase tracking-[0.14em] text-text-muted hover:text-text-primary"
              onClick={onEditSupplier}
            >
              <PencilIcon />
              Bearbeiten
            </button>
            <button
              type="button"
              className="inline-flex items-center gap-1 rounded border border-danger/40 px-2 py-1 text-[10px] uppercase tracking-[0.14em] text-danger/80 hover:bg-danger/10 hover:text-danger"
              onClick={onDeleteSupplier}
            >
              <TrashIcon />
              Löschen
            </button>
          </div>

          <div className="mt-2 grid grid-cols-1 gap-1 text-text-muted sm:grid-cols-2 sm:gap-4">
            <p>E-Mail-Domain: {row.email_domain || '—'}</p>
            <p>Status: {row.status || '—'}</p>
          </div>

          <div className="mt-3">
            <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
              <p className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Ansprechpartner</p>
              {onAddContact && (
                <button
                  type="button"
                  className="rounded border border-border-glow/60 px-2 py-0.5 text-[10px] uppercase tracking-[0.14em] text-text-muted hover:text-text-primary"
                  onClick={onAddContact}
                >
                  + Kontakt
                </button>
              )}
            </div>
            <SupplierContactsTable
              contacts={contacts}
              onEditContact={onEditContact}
              onDeleteContact={onDeleteContact}
              editingContactId={editingContact?.contactId}
            />
          </div>

          {isEditingSupplier && (
            <div className="mt-3 rounded border border-border-glow/40 bg-bg-base/30 p-3">
              <p className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Lieferant bearbeiten</p>
              <SupplierForm form={supplierForm} setForm={setSupplierForm} />
              <div className="mt-3 flex flex-wrap gap-2">
                <button
                  type="button"
                  className="askb-button-primary px-3 py-1.5 text-[10px] uppercase tracking-[0.16em]"
                  disabled={supplierSavePending}
                  onClick={onSaveSupplier}
                >
                  Speichern
                </button>
                <button
                  type="button"
                  className="rounded border border-border-glow/60 px-3 py-1.5 text-[10px] uppercase tracking-[0.16em] text-text-muted"
                  onClick={onCancelSupplierEdit}
                >
                  Abbrechen
                </button>
                {onOpenBankModal ? (
                  <button
                    type="button"
                    className="rounded border border-accent-soft/60 px-3 py-1.5 text-[10px] uppercase tracking-[0.16em] text-text-primary"
                    onClick={onOpenBankModal}
                  >
                    Bankverbindung
                  </button>
                ) : null}
              </div>
            </div>
          )}

          {isEditingContact && (
            <div className="mt-3">
              <SupplierContactEditor
                contactForm={contactForm}
                setContactForm={setContactForm}
                selectedContactId={editingContact.contactId}
                onNewContact={onAddContact}
                onClose={onCancelContactEdit}
                onSave={onSaveContact}
                saveDisabled={contactSavePending}
                saveLabel={editingContact.contactId ? 'Kontakt speichern' : 'Kontakt anlegen'}
              />
            </div>
          )}
        </div>
      )}
    </article>
  )
}
