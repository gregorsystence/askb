export function emptySupplierForm() {
  return {
    company: '',
    name: '',
    first_name: '',
    category: '',
    email: '',
    phone: '',
    mobile_phone: '',
    fax_number: '',
    street: '',
    house_number: '',
    postal_code: '',
    city: '',
    country: 'Deutschland',
    tax_id: '',
    status: 'active',
    notes: '',
    email_domain: '',
  }
}

export function emptySupplierContactForm() {
  return {
    first_name: '',
    last_name: '',
    email: '',
    phone: '',
    position: '',
    notes: '',
    active: true,
  }
}

export function supplierDisplayName(row) {
  if (row?.company) return row.company
  const person = [row?.first_name, row?.name].filter(Boolean).join(' ').trim()
  return person || row?.name || '—'
}

export function buildSupplierPayload(form) {
  return {
    company: form.company.trim() || null,
    name: form.name.trim() || null,
    first_name: form.first_name.trim() || null,
    category: form.category.trim() || null,
    email: form.email.trim() || null,
    phone: form.phone.trim() || null,
    mobile_phone: form.mobile_phone.trim() || null,
    fax_number: form.fax_number.trim() || null,
    street: form.street.trim() || null,
    house_number: form.house_number.trim() || null,
    postal_code: form.postal_code.trim() || null,
    city: form.city.trim() || null,
    country: form.country || 'Deutschland',
    tax_id: form.tax_id.trim() || null,
    status: form.status || 'active',
    notes: form.notes.trim() || null,
    email_domain: form.email_domain.trim() || null,
  }
}

export function buildSupplierContactPayload(contactForm, supplierId) {
  return {
    supplier_id: supplierId,
    first_name: contactForm.first_name.trim() || null,
    last_name: contactForm.last_name.trim() || null,
    email: contactForm.email.trim() || null,
    phone: contactForm.phone.trim() || null,
    position: contactForm.position.trim() || null,
    notes: contactForm.notes.trim() || null,
    active: Boolean(contactForm.active),
  }
}

export function hasContactInput(contactForm) {
  return Boolean(
    contactForm.first_name.trim()
    || contactForm.last_name.trim()
    || contactForm.email.trim()
    || contactForm.phone.trim()
    || contactForm.position.trim(),
  )
}

export function supplierHasMinimumData(form) {
  return Boolean(form.company.trim() || form.name.trim() || form.first_name.trim())
}
