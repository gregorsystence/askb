import { SupplierContactEditor, SupplierForm } from '../suppliers/SupplierContactEditor'

function FormInput({ label, value, onChange }) {
  return (
    <label className="flex flex-col gap-1">
      <span className="text-xs uppercase tracking-[0.18em] text-text-muted">{label}</span>
      <input className="askb-input" value={value || ''} onChange={(event) => onChange(event.target.value)} />
    </label>
  )
}

export function FinanzamtContactEditor({ footerNote, ...props }) {
  return (
    <div>
      <SupplierContactEditor {...props} />
      {footerNote ? <p className="mt-2 text-xs text-text-muted">{footerNote}</p> : null}
    </div>
  )
}

export function FinanzamtForm({ form, setForm }) {
  return (
    <div className="mt-3 grid gap-3 sm:grid-cols-2">
      <FormInput label="Finanzamt (Name)" value={form.name} onChange={(value) => setForm((prev) => ({ ...prev, name: value }))} />
      <FormInput label="Bezeichnung / Zusatz" value={form.company} onChange={(value) => setForm((prev) => ({ ...prev, company: value }))} />
      <FormInput label="Aktenzeichen" value={form.file_reference} onChange={(value) => setForm((prev) => ({ ...prev, file_reference: value }))} />
      <FormInput label="E-Mail" value={form.email} onChange={(value) => setForm((prev) => ({ ...prev, email: value }))} />
      <FormInput label="Telefon" value={form.phone} onChange={(value) => setForm((prev) => ({ ...prev, phone: value }))} />
      <FormInput label="Mobil" value={form.mobile_phone} onChange={(value) => setForm((prev) => ({ ...prev, mobile_phone: value }))} />
      <FormInput label="Fax" value={form.fax_number} onChange={(value) => setForm((prev) => ({ ...prev, fax_number: value }))} />
      <FormInput label="Straße" value={form.street} onChange={(value) => setForm((prev) => ({ ...prev, street: value }))} />
      <FormInput label="Hausnummer" value={form.house_number} onChange={(value) => setForm((prev) => ({ ...prev, house_number: value }))} />
      <FormInput label="PLZ" value={form.postal_code} onChange={(value) => setForm((prev) => ({ ...prev, postal_code: value }))} />
      <FormInput label="Ort" value={form.city} onChange={(value) => setForm((prev) => ({ ...prev, city: value }))} />
      <FormInput label="Land" value={form.country} onChange={(value) => setForm((prev) => ({ ...prev, country: value }))} />
      <FormInput label="Steuer-Nr. / USt-ID" value={form.tax_id} onChange={(value) => setForm((prev) => ({ ...prev, tax_id: value }))} />
      <label className="flex flex-col gap-1">
        <span className="text-xs uppercase tracking-[0.18em] text-text-muted">Status</span>
        <select className="askb-input" value={form.status} onChange={(e) => setForm((prev) => ({ ...prev, status: e.target.value }))}>
          <option value="active">active</option>
          <option value="inactive">inactive</option>
          <option value="unconfirmed">unconfirmed</option>
        </select>
      </label>
      <label className="sm:col-span-2 flex flex-col gap-1">
        <span className="text-xs uppercase tracking-[0.18em] text-text-muted">Notizen</span>
        <textarea className="askb-input min-h-[90px]" value={form.notes} onChange={(e) => setForm((prev) => ({ ...prev, notes: e.target.value }))} />
      </label>
    </div>
  )
}
