function FormInput({ label, value, onChange }) {
  return (
    <label className="flex flex-col gap-1">
      <span className="text-xs uppercase tracking-[0.18em] text-text-muted">{label}</span>
      <input className="askb-input" value={value || ''} onChange={(event) => onChange(event.target.value)} />
    </label>
  )
}

export function SupplierContactEditor({
  contactForm,
  setContactForm,
  selectedContactId,
  onNewContact,
  onSave,
  onClose,
  saveDisabled,
  saveLabel,
}) {
  return (
    <div className="rounded border border-border-glow/40 bg-bg-base/20 p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-[10px] uppercase tracking-[0.18em] text-text-muted">Ansprechpartner bearbeiten</p>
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
          {onClose && (
            <button
              type="button"
              className="rounded border border-border-glow/60 px-3 py-1 text-[10px] uppercase tracking-[0.16em] text-text-muted hover:text-text-primary"
              onClick={onClose}
            >
              Schließen
            </button>
          )}
        </div>
      </div>
      <div className="mt-3 grid gap-3 sm:grid-cols-2">
        <FormInput label="Vorname" value={contactForm.first_name} onChange={(v) => setContactForm((p) => ({ ...p, first_name: v }))} />
        <FormInput label="Nachname" value={contactForm.last_name} onChange={(v) => setContactForm((p) => ({ ...p, last_name: v }))} />
        <FormInput label="Telefon" value={contactForm.phone} onChange={(v) => setContactForm((p) => ({ ...p, phone: v }))} />
        <FormInput label="E-Mail" value={contactForm.email} onChange={(v) => setContactForm((p) => ({ ...p, email: v }))} />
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

export function SupplierForm({ form, setForm }) {
  return (
    <div className="mt-3 grid gap-3 sm:grid-cols-2">
      <FormInput label="Firma" value={form.company} onChange={(value) => setForm((prev) => ({ ...prev, company: value }))} />
      <FormInput
        label="Nachname (Einzelunternehmer, optional)"
        value={form.name}
        onChange={(value) => setForm((prev) => ({ ...prev, name: value }))}
      />
      <FormInput
        label="Vorname (Einzelunternehmer, optional)"
        value={form.first_name}
        onChange={(value) => setForm((prev) => ({ ...prev, first_name: value }))}
      />
      <FormInput label="Kategorie" value={form.category} onChange={(value) => setForm((prev) => ({ ...prev, category: value }))} />
      <FormInput label="E-Mail (Firma)" value={form.email} onChange={(value) => setForm((prev) => ({ ...prev, email: value }))} />
      <FormInput label="E-Mail-Domain" value={form.email_domain} onChange={(value) => setForm((prev) => ({ ...prev, email_domain: value }))} />
      <FormInput label="Telefon (Firma)" value={form.phone} onChange={(value) => setForm((prev) => ({ ...prev, phone: value }))} />
      <FormInput label="Mobile Phone" value={form.mobile_phone} onChange={(value) => setForm((prev) => ({ ...prev, mobile_phone: value }))} />
      <FormInput label="Fax Nr" value={form.fax_number} onChange={(value) => setForm((prev) => ({ ...prev, fax_number: value }))} />
      <FormInput label="Straße" value={form.street} onChange={(value) => setForm((prev) => ({ ...prev, street: value }))} />
      <FormInput label="Hausnummer" value={form.house_number} onChange={(value) => setForm((prev) => ({ ...prev, house_number: value }))} />
      <FormInput label="PLZ" value={form.postal_code} onChange={(value) => setForm((prev) => ({ ...prev, postal_code: value }))} />
      <FormInput label="Ort" value={form.city} onChange={(value) => setForm((prev) => ({ ...prev, city: value }))} />
      <FormInput label="Land" value={form.country} onChange={(value) => setForm((prev) => ({ ...prev, country: value }))} />
      <FormInput label="NIP / USt-ID" value={form.tax_id} onChange={(value) => setForm((prev) => ({ ...prev, tax_id: value }))} />
      <FormInput label="Kundennummer" value={form.kundennummer} onChange={(value) => setForm((prev) => ({ ...prev, kundennummer: value }))} />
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
        <span className="text-xs uppercase tracking-[0.18em] text-text-muted">Notizen / Quellen</span>
        <textarea
          className="askb-input min-h-[90px]"
          value={form.notes}
          onChange={(event) => setForm((prev) => ({ ...prev, notes: event.target.value }))}
        />
      </label>
    </div>
  )
}
