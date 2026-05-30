export function emptyFinanzamtForm() {
  return {
    name: '',
    company: '',
    email: '',
    phone: '',
    mobile_phone: '',
    fax_number: '',
    street: '',
    house_number: '',
    postal_code: '',
    city: '',
    country: 'Deutschland',
    file_reference: '',
    tax_id: '',
    status: 'active',
    notes: '',
  }
}

export function emptyFinanzamtContactForm() {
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

export function finanzamtDisplayName(row) {
  if (row?.company?.trim()) return row.company.trim()
  return row?.name?.trim() || '—'
}

export function formatFinanzamtAddressLines(row) {
  const street = [row?.street, row?.house_number].filter(Boolean).join(' ').trim()
  const cityLine = [row?.postal_code, row?.city].filter(Boolean).join(' ').trim()
  const country = row?.country?.trim()
  const lines = [street, cityLine, country].filter(Boolean)
  return lines.length ? lines : ['—']
}

export function finanzamtFormFromRow(row) {
  return {
    name: row.name || '',
    company: row.company || '',
    email: row.email || '',
    phone: row.phone || '',
    mobile_phone: row.mobile_phone || '',
    fax_number: row.fax_number || '',
    street: row.street || '',
    house_number: row.house_number || '',
    postal_code: row.postal_code || '',
    city: row.city || '',
    country: row.country || 'Deutschland',
    file_reference: row.file_reference || '',
    tax_id: row.tax_id || '',
    status: row.status || 'active',
    notes: row.notes || '',
  }
}

export function finanzamtContactFormFromRow(contact) {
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

function finanzamtFieldPayload(form) {
  return {
    name: form.name.trim() || null,
    company: form.company.trim() || null,
    email: form.email.trim() || null,
    phone: form.phone.trim() || null,
    mobile_phone: form.mobile_phone.trim() || null,
    fax_number: form.fax_number.trim() || null,
    street: form.street.trim() || null,
    house_number: form.house_number.trim() || null,
    postal_code: form.postal_code.trim() || null,
    city: form.city.trim() || null,
    country: form.country || 'Deutschland',
    file_reference: form.file_reference.trim() || null,
    tax_id: form.tax_id.trim() || null,
    status: form.status || 'active',
    notes: form.notes.trim() || null,
  }
}

export function buildFinanzamtPayload(form, mandantId) {
  return {
    mandant_id: mandantId,
    ...finanzamtFieldPayload(form),
  }
}

export function buildFinanzamtUpdatePayload(form) {
  return finanzamtFieldPayload(form)
}

export function buildFinanzamtContactPayload(contactForm, finanzamtId) {
  return {
    finanzamt_id: finanzamtId,
    first_name: contactForm.first_name.trim() || null,
    last_name: contactForm.last_name.trim() || null,
    email: contactForm.email.trim() || null,
    phone: contactForm.phone.trim() || null,
    position: contactForm.position.trim() || null,
    notes: contactForm.notes.trim() || null,
    active: Boolean(contactForm.active),
  }
}

