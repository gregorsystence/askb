/**
 * Payment-lokaler Create-Entity-Helper.
 *
 * Enthält die im Zahlungs-/Klassifizierungs-Workspace genutzten Create-Entity-
 * Funktionen. Bewusst lokal gehalten, damit die geteilte
 * `email_import/adding_while_classification.ts` (E-Mail-Importer) nicht
 * angefasst wird.
 */

export type CreateEntityFieldMeta = {
  key: string
  kind?: 'text' | 'checkbox' | 'select'
  options?: Array<{ value: string; label: string }>
}

export type StageRowLike = {
  entity_kind?: string | null
  prematch_entity_id?: string | null
  sender_email?: string | null
  sender_name?: string | null
  prematch_label?: string | null
}

const STATUS_OPTIONS = [
  { value: 'active', label: 'Aktiv' },
  { value: 'inactive', label: 'Inaktiv' },
]

const CREATE_ENTITY_FIELDS: Record<string, CreateEntityFieldMeta[]> = {
  create_other_contact: [
    { key: 'email' },
    { key: 'firma' },
    { key: 'contact_firstname' },
    { key: 'contact_lastname' },
    { key: 'notes' },
  ],
  create_subunternehmer: [
    { key: 'contractor_name' },
    { key: 'contractor_first_name' },
    { key: 'contractor_company' },
    { key: 'contractor_phone' },
    { key: 'contractor_email' },
    { key: 'contractor_email_alt_1' },
    { key: 'contractor_email_alt_2' },
    { key: 'contractor_street' },
    { key: 'contractor_house_number' },
    { key: 'contractor_postal_code' },
    { key: 'contractor_city' },
    { key: 'contractor_country' },
    { key: 'contractor_sstart' },
    { key: 'contractor_contract_nr_germany' },
    { key: 'contractor_contract_nr_poland' },
    { key: 'contractor_tax_id_pl_nip' },
    { key: 'contractor_notes' },
    { key: 'contractor_active', kind: 'checkbox' },
  ],
  create_lieferant: [
    { key: 'company' },
    { key: 'name' },
    { key: 'first_name' },
    { key: 'category' },
    { key: 'email' },
    { key: 'email_domain' },
    { key: 'phone' },
    { key: 'mobile_phone' },
    { key: 'fax_number' },
    { key: 'street' },
    { key: 'house_number' },
    { key: 'postal_code' },
    { key: 'city' },
    { key: 'country' },
    { key: 'tax_id' },
    { key: 'kundennummer' },
    { key: 'status', kind: 'select', options: STATUS_OPTIONS },
    { key: 'notes' },
  ],
  create_kunde: [
    { key: 'company_name' },
    { key: 'street' },
    { key: 'house_number' },
    { key: 'postal_code' },
    { key: 'city' },
    { key: 'country' },
    { key: 'customer_email' },
    { key: 'customer_phone' },
    { key: 'customer_domain' },
    { key: 'status', kind: 'select', options: STATUS_OPTIONS },
    { key: 'notes' },
  ],
  create_mandant: [
    { key: 'company_name' },
    { key: 'street' },
    { key: 'house_number' },
    { key: 'postal_code' },
    { key: 'city' },
    { key: 'country' },
    { key: 'email_domain' },
    { key: 'status', kind: 'select', options: STATUS_OPTIONS },
    { key: 'notes' },
  ],
  create_kundenkontakt: [
    { key: 'customer_id' },
    { key: 'first_name' },
    { key: 'last_name' },
    { key: 'email' },
    { key: 'phone' },
    { key: 'position' },
    { key: 'notes' },
    { key: 'active', kind: 'checkbox' },
  ],
  create_lieferantenkontakt: [
    { key: 'supplier_id' },
    { key: 'first_name' },
    { key: 'last_name' },
    { key: 'email' },
    { key: 'phone' },
    { key: 'position' },
    { key: 'notes' },
    { key: 'active', kind: 'checkbox' },
  ],
  create_subunternehmerkontakt: [
    { key: 'contractor_id' },
    { key: 'first_name' },
    { key: 'last_name' },
    { key: 'email' },
    { key: 'phone' },
    { key: 'position' },
    { key: 'notes' },
    { key: 'active', kind: 'checkbox' },
  ],
}

function trimOrNull(value: unknown): string | null {
  const text = String(value ?? '').trim()
  return text || null
}

export function createEntityFieldMeta(action: string): CreateEntityFieldMeta[] {
  return CREATE_ENTITY_FIELDS[action] || CREATE_ENTITY_FIELDS.create_subunternehmer
}

export function defaultCreateEntityValues(
  action: string,
  row: StageRowLike,
  suggestion: Record<string, unknown> = {},
): Record<string, unknown> {
  const senderEmail = String(row.sender_email || suggestion.sender_email || '').trim()
  const senderName = String(row.sender_name || '').trim()
  const firstName = String(suggestion.first_name || suggestion.sender_firstname || '').trim()
  const lastName = String(suggestion.last_name || suggestion.sender_name || senderName || '').trim()
  const company = String(suggestion.sender_company || row.prematch_label || '').trim()
  const street = String(suggestion.sender_street || '').trim()
  const houseNumber = String(suggestion.sender_hausnr || '').trim()
  const postalCode = String(suggestion.sender_plz || '').trim()
  const city = String(suggestion.sender_city || '').trim()
  const country = String(suggestion.sender_country || 'Deutschland').trim() || 'Deutschland'

  const baseContact = {
    first_name: firstName || '',
    last_name: lastName || '',
    email: senderEmail,
    phone: String(suggestion.phone || '').trim(),
    position: String(suggestion.position || '').trim(),
    notes: '',
    active: true,
  }

  if (action === 'create_other_contact') {
    return {
      email: senderEmail,
      firma: company,
      contact_firstname: firstName,
      contact_lastname: lastName,
      notes: '',
    }
  }
  if (action === 'create_kundenkontakt') {
    return { ...baseContact, customer_id: String(row.prematch_entity_id || suggestion.customer_id || '').trim() }
  }
  if (action === 'create_lieferantenkontakt') {
    return { ...baseContact, supplier_id: String(row.prematch_entity_id || suggestion.supplier_id || '').trim() }
  }
  if (action === 'create_subunternehmerkontakt') {
    return { ...baseContact, contractor_id: String(row.prematch_entity_id || suggestion.contractor_id || '').trim() }
  }
  if (action === 'create_kunde') {
    return {
      company_name: company || senderName || '',
      street,
      house_number: houseNumber,
      postal_code: postalCode,
      city,
      country,
      customer_email: senderEmail,
      customer_phone: '',
      customer_domain: senderEmail.includes('@') ? senderEmail.split('@')[1] : '',
      status: 'active',
      notes: '',
    }
  }
  if (action === 'create_lieferant') {
    return {
      company,
      name: company || lastName || senderName || '',
      first_name: firstName,
      category: '',
      email: senderEmail,
      email_domain: senderEmail.includes('@') ? senderEmail.split('@')[1] : '',
      phone: '',
      mobile_phone: '',
      fax_number: '',
      street,
      house_number: houseNumber,
      postal_code: postalCode,
      city,
      country,
      tax_id: '',
      kundennummer: '',
      status: 'active',
      notes: '',
    }
  }
  if (action === 'create_mandant') {
    return {
      company_name: company || senderName || '',
      street,
      house_number: houseNumber,
      postal_code: postalCode,
      city,
      country,
      email_domain: senderEmail.includes('@') ? senderEmail.split('@')[1] : '',
      status: 'active',
      notes: '',
    }
  }
  return {
    contractor_name: lastName || senderName || '',
    contractor_first_name: firstName,
    contractor_company: company,
    contractor_phone: '',
    contractor_email: senderEmail,
    contractor_email_alt_1: '',
    contractor_email_alt_2: '',
    contractor_street: street,
    contractor_house_number: houseNumber,
    contractor_postal_code: postalCode,
    contractor_city: city,
    contractor_country: country,
    contractor_sstart: '',
    contractor_contract_nr_germany: '',
    contractor_contract_nr_poland: '',
    contractor_tax_id_pl_nip: '',
    contractor_notes: '',
    contractor_active: true,
  }
}

export function buildCreateEntitySubmitPayload(
  action: string,
  values: Record<string, unknown>,
  row: StageRowLike,
): Record<string, unknown> {
  const v = values || {}
  const senderEmail = String(row.sender_email || '').trim()

  if (action === 'create_kundenkontakt') {
    return {
      customer_id: trimOrNull(v.customer_id) || trimOrNull(row.prematch_entity_id),
      first_name: trimOrNull(v.first_name),
      last_name: trimOrNull(v.last_name) || trimOrNull(row.sender_name),
      email: trimOrNull(v.email) || senderEmail || null,
      phone: trimOrNull(v.phone),
      position: trimOrNull(v.position),
      notes: trimOrNull(v.notes),
      active: v.active !== false,
    }
  }
  if (action === 'create_lieferantenkontakt') {
    return {
      supplier_id: trimOrNull(v.supplier_id),
      first_name: trimOrNull(v.first_name),
      last_name: trimOrNull(v.last_name) || trimOrNull(row.sender_name),
      email: trimOrNull(v.email) || senderEmail || null,
      phone: trimOrNull(v.phone),
      position: trimOrNull(v.position),
      notes: trimOrNull(v.notes),
      active: v.active !== false,
    }
  }
  if (action === 'create_subunternehmerkontakt') {
    return {
      contractor_id: trimOrNull(v.contractor_id) || trimOrNull(row.prematch_entity_id),
      first_name: trimOrNull(v.first_name),
      last_name: trimOrNull(v.last_name) || trimOrNull(row.sender_name),
      email: trimOrNull(v.email) || senderEmail || null,
      phone: trimOrNull(v.phone),
      position: trimOrNull(v.position),
      notes: trimOrNull(v.notes),
      active: v.active !== false,
    }
  }
  if (action === 'create_kunde') {
    return {
      company_name: trimOrNull(v.company_name) || trimOrNull(row.sender_name) || 'Neue Firma',
      street: trimOrNull(v.street),
      house_number: trimOrNull(v.house_number),
      postal_code: trimOrNull(v.postal_code),
      city: trimOrNull(v.city),
      country: trimOrNull(v.country) || 'Deutschland',
      customer_email: trimOrNull(v.customer_email) || senderEmail || null,
      customer_phone: trimOrNull(v.customer_phone),
      customer_domain: trimOrNull(v.customer_domain),
      status: trimOrNull(v.status) || 'active',
      notes: trimOrNull(v.notes),
    }
  }
  if (action === 'create_lieferant') {
    return {
      company: trimOrNull(v.company),
      name: trimOrNull(v.name) || trimOrNull(v.company) || trimOrNull(row.sender_name) || 'Neuer Lieferant',
      first_name: trimOrNull(v.first_name),
      category: trimOrNull(v.category),
      email: trimOrNull(v.email) || senderEmail || null,
      email_domain: trimOrNull(v.email_domain),
      phone: trimOrNull(v.phone),
      mobile_phone: trimOrNull(v.mobile_phone),
      fax_number: trimOrNull(v.fax_number),
      street: trimOrNull(v.street),
      house_number: trimOrNull(v.house_number),
      postal_code: trimOrNull(v.postal_code),
      city: trimOrNull(v.city),
      country: trimOrNull(v.country) || 'Deutschland',
      tax_id: trimOrNull(v.tax_id),
      kundennummer: trimOrNull(v.kundennummer),
      status: trimOrNull(v.status) || 'active',
      notes: trimOrNull(v.notes),
    }
  }
  if (action === 'create_mandant') {
    return {
      company_name: trimOrNull(v.company_name) || trimOrNull(row.sender_name) || 'Neuer Mandant',
      street: trimOrNull(v.street),
      house_number: trimOrNull(v.house_number),
      postal_code: trimOrNull(v.postal_code),
      city: trimOrNull(v.city),
      country: trimOrNull(v.country) || 'Deutschland',
      email_domain: trimOrNull(v.email_domain),
      status: trimOrNull(v.status) || 'active',
      notes: trimOrNull(v.notes),
    }
  }
  return {
    contractor_name: trimOrNull(v.contractor_name) || trimOrNull(row.sender_name) || 'Unbekannt',
    contractor_first_name: trimOrNull(v.contractor_first_name),
    contractor_company: trimOrNull(v.contractor_company),
    contractor_email: trimOrNull(v.contractor_email) || senderEmail || null,
    contractor_email_alt_1: trimOrNull(v.contractor_email_alt_1),
    contractor_email_alt_2: trimOrNull(v.contractor_email_alt_2),
    contractor_phone: trimOrNull(v.contractor_phone),
    contractor_street: trimOrNull(v.contractor_street),
    contractor_house_number: trimOrNull(v.contractor_house_number),
    contractor_postal_code: trimOrNull(v.contractor_postal_code),
    contractor_city: trimOrNull(v.contractor_city),
    contractor_country: trimOrNull(v.contractor_country) || 'Deutschland',
    contractor_sstart: trimOrNull(v.contractor_sstart),
    contractor_contract_nr_germany: trimOrNull(v.contractor_contract_nr_germany),
    contractor_contract_nr_poland: trimOrNull(v.contractor_contract_nr_poland),
    contractor_tax_id_pl_nip: trimOrNull(v.contractor_tax_id_pl_nip),
    contractor_notes: trimOrNull(v.contractor_notes),
    contractor_active: v.contractor_active !== false,
  }
}
