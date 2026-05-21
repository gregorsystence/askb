import { EmailLink } from '../../components/EmailLink'

export function SupplierContactsTable({ contacts, onRowClick, selectedContactId = null }) {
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
            <th className="px-1 py-2 font-normal">Telefon</th>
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
              <td className="px-1 py-2 align-top break-all"><EmailLink email={contact.email} stopPropagation /></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
