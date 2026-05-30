import { createEntityFieldMeta } from '../../pages/payment_import/createEntityForClassification'
import { createEntityModalTitle } from '../../pages/email_import/adding_while_classification'

const FIELD_LABELS = {
  contractor_first_name: 'Vorname',
  contractor_name: 'Nachname',
  contractor_company: 'Firma',
  contractor_phone: 'Telefon',
  contractor_email: 'E-Mail',
  contractor_email_alt_1: 'E-Mail (Alt 1)',
  contractor_email_alt_2: 'E-Mail (Alt 2)',
  contractor_street: 'Strasse',
  contractor_house_number: 'Hausnummer',
  contractor_postal_code: 'PLZ',
  contractor_city: 'Ort',
  contractor_country: 'Land',
  contractor_sstart: 'Startdatum',
  contractor_contract_nr_germany: 'Vertragsnr. DE',
  contractor_contract_nr_poland: 'Vertragsnr. PL',
  contractor_tax_id_pl_nip: 'NIP (PL)',
  contractor_notes: 'Notiz',
  contractor_active: 'Aktiv',
  company: 'Firma',
  name: 'Name/Firma',
  first_name: 'Vorname',
  category: 'Kategorie',
  email: 'E-Mail',
  email_domain: 'E-Mail-Domain',
  phone: 'Telefon',
  mobile_phone: 'Mobil',
  fax_number: 'Fax',
  street: 'Strasse',
  house_number: 'Hausnummer',
  postal_code: 'PLZ',
  city: 'Ort',
  country: 'Land',
  tax_id: 'Steuernummer',
  kundennummer: 'Kundennummer',
  status: 'Status',
  company_name: 'Firmenname',
  customer_email: 'E-Mail',
  customer_phone: 'Telefon',
  customer_domain: 'Domain',
  contractor_id: 'Subunternehmer',
  customer_id: 'Kunde',
  supplier_id: 'Lieferant',
  last_name: 'Nachname',
  position: 'Position',
  notes: 'Notiz',
  active: 'Aktiv',
  firma: 'Firma',
  contact_firstname: 'Vorname',
  contact_lastname: 'Nachname',
}

export function CreateEntityWhileClassifyingModal({
  form,
  onChange,
  onSubmit,
  onCancel,
  pending = false,
  contractors = [],
  suppliers = [],
  customers = [],
}) {
  if (!form) return null

  const fields = createEntityFieldMeta(form.action)

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4">
      <section className="askb-card w-full max-w-3xl p-5" onClick={(event) => event.stopPropagation()}>
        <p className="text-xs uppercase tracking-[0.24em] text-text-muted">
          {createEntityModalTitle(form.action)}
        </p>
        <div className="mt-3 grid gap-3 md:grid-cols-2">
          {fields.map((fieldMeta) => {
            const key = fieldMeta.key
            const label = FIELD_LABELS[key] || key
            const value = form.values?.[key]
            if (key === 'customer_id') {
              return (
                <label key={key} className="flex flex-col gap-1 md:col-span-2">
                  <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">{label}</span>
                  <select className="askb-input" value={value || ''} onChange={(e) => onChange(key, e.target.value)}>
                    <option value="">— Kunde wählen —</option>
                    {customers.map((customer) => (
                      <option key={customer.id} value={customer.id}>{customer.company_name}</option>
                    ))}
                  </select>
                </label>
              )
            }
            if (key === 'supplier_id') {
              return (
                <label key={key} className="flex flex-col gap-1 md:col-span-2">
                  <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">{label}</span>
                  <select className="askb-input" value={value || ''} onChange={(e) => onChange(key, e.target.value)}>
                    <option value="">— Lieferant wählen —</option>
                    {suppliers.map((supplier) => (
                      <option key={supplier.id} value={supplier.id}>{supplier.name || supplier.company}</option>
                    ))}
                  </select>
                </label>
              )
            }
            if (key === 'contractor_id') {
              return (
                <label key={key} className="flex flex-col gap-1 md:col-span-2">
                  <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">{label}</span>
                  <select className="askb-input" value={value || ''} onChange={(e) => onChange(key, e.target.value)}>
                    <option value="">— Subunternehmer wählen —</option>
                    {contractors.map((contractor) => (
                      <option key={contractor.id} value={contractor.id}>
                        {`${contractor.contractor_name || ''} ${contractor.contractor_first_name || ''}`.trim()}
                        {contractor.contractor_company ? ` (${contractor.contractor_company})` : ''}
                      </option>
                    ))}
                  </select>
                </label>
              )
            }
            if (fieldMeta.kind === 'checkbox') {
              return (
                <label key={key} className="flex items-center gap-2 md:col-span-2">
                  <input type="checkbox" checked={Boolean(value)} onChange={(e) => onChange(key, e.target.checked)} />
                  <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">{label}</span>
                </label>
              )
            }
            if (fieldMeta.kind === 'select') {
              return (
                <label key={key} className="flex flex-col gap-1">
                  <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">{label}</span>
                  <select
                    className="askb-input"
                    value={value || fieldMeta.options?.[0]?.value || ''}
                    onChange={(e) => onChange(key, e.target.value)}
                  >
                    {(fieldMeta.options || []).map((opt) => (
                      <option key={opt.value} value={opt.value}>{opt.label}</option>
                    ))}
                  </select>
                </label>
              )
            }
            return (
              <label key={key} className="flex flex-col gap-1">
                <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">{label}</span>
                <input className="askb-input" value={value ?? ''} onChange={(e) => onChange(key, e.target.value)} />
              </label>
            )
          })}
        </div>
        <div className="mt-4 flex gap-2">
          <button
            type="button"
            className="askb-button-primary px-4 py-2 text-xs uppercase tracking-[0.16em]"
            disabled={pending}
            onClick={onSubmit}
          >
            Übernehmen
          </button>
          <button
            type="button"
            className="rounded border border-border-glow/60 px-4 py-2 text-xs uppercase tracking-[0.16em] text-text-muted"
            onClick={onCancel}
          >
            Abbrechen
          </button>
        </div>
      </section>
    </div>
  )
}
