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
    kundennummer: '',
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
  if (row?.company?.trim()) return row.company.trim()
  const person = [row?.first_name, row?.name].filter(Boolean).join(' ').trim()
  return person || '—'
}

export function formatSupplierAddress(row) {
  const street = [row?.street, row?.house_number].filter(Boolean).join(' ').trim()
  const cityLine = [row?.postal_code, row?.city].filter(Boolean).join(' ').trim()
  const parts = [street, cityLine, row?.country?.trim()].filter(Boolean)
  return parts.length ? parts.join(', ') : '—'
}

export function formatSupplierAddressLines(row) {
  const street = [row?.street, row?.house_number].filter(Boolean).join(' ').trim()
  const cityLine = [row?.postal_code, row?.city].filter(Boolean).join(' ').trim()
  const country = row?.country?.trim()
  const lines = [street, cityLine, country].filter(Boolean)
  return lines.length ? lines : ['—']
}

export function supplierFormFromRow(row) {
  return {
    company: row.company || '',
    name: row.name || '',
    first_name: row.first_name || '',
    category: row.category || '',
    email: row.email || '',
    email_domain: row.email_domain || '',
    phone: row.phone || '',
    mobile_phone: row.mobile_phone || '',
    fax_number: row.fax_number || '',
    street: row.street || '',
    house_number: row.house_number || '',
    postal_code: row.postal_code || '',
    city: row.city || '',
    country: row.country || 'Deutschland',
    tax_id: row.tax_id || '',
    kundennummer: row.kundennummer || '',
    status: row.status || 'active',
    notes: row.notes || '',
  }
}

export function supplierContactFormFromRow(contact) {
  return {
    first_name: contact.first_name || '',
    last_name: contact.last_name || '',
    email: contact.email || '',
    phone: contact.phone || '',
    position: contact.position || '',
    notes: contact.notes || '',
    active: Boolean(contact.active),
  }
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
    kundennummer: form.kundennummer.trim() || null,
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
