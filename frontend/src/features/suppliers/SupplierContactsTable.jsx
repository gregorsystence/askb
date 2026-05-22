import { EmailLink } from '../../components/EmailLink'
import { PencilIcon } from './PencilIcon'
import { TrashIcon } from './TrashIcon'

function contactLabel(contact) {
  return [contact.first_name, contact.last_name].filter(Boolean).join(' ').trim() || 'Ansprechpartner'
}

export function SupplierContactsTable({
  contacts,
  onEditContact,
  onDeleteContact,
  editingContactId = null,
}) {
  if (!contacts.length) {
    return <p className="text-xs text-text-muted">Keine Ansprechpartner hinterlegt.</p>
  }

  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[420px] border-collapse text-xs">
        <thead>
          <tr className="border-b border-border-glow/40 text-left text-[10px] uppercase tracking-[0.14em] text-text-muted">
            <th className="px-1 py-1.5 font-normal">Name</th>
            <th className="px-1 py-1.5 font-normal">Telefon</th>
            <th className="px-1 py-1.5 font-normal">E-Mail</th>
            <th className="px-1 py-1.5 font-normal text-right">Aktionen</th>
          </tr>
        </thead>
        <tbody>
          {contacts.map((contact) => (
            <tr
              key={contact.id}
              className={`border-b border-border-glow/20 text-text-primary ${String(editingContactId) === String(contact.id) ? 'bg-accent-soft/10' : ''}`}
            >
              <td className="px-1 py-1.5 align-top">{contactLabel(contact)}</td>
              <td className="px-1 py-1.5 align-top">{contact.phone || '—'}</td>
              <td className="px-1 py-1.5 align-top break-all">
                <EmailLink email={contact.email} stopPropagation />
              </td>
              <td className="px-1 py-1.5 align-top">
                <div className="flex justify-end gap-1">
                  {onEditContact && (
                    <button
                      type="button"
                      className="rounded border border-border-glow/60 p-1 text-text-muted hover:text-text-primary"
                      aria-label={`${contactLabel(contact)} bearbeiten`}
                      onClick={() => onEditContact(contact)}
                    >
                      <PencilIcon />
                    </button>
                  )}
                  {onDeleteContact && (
                    <button
                      type="button"
                      className="rounded border border-danger/40 p-1 text-danger/80 hover:bg-danger/10 hover:text-danger"
                      aria-label={`${contactLabel(contact)} löschen`}
                      onClick={() => onDeleteContact(contact)}
                    >
                      <TrashIcon />
                    </button>
                  )}
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
