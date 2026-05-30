function formatOtherContactLabel(row) {
  return [row?.contact_label, row?.firma, row?.email].filter(Boolean).join(' · ') || row?.id || '—'
}

/** Build { value, label } options for entity picker — Firma · Vorname Nachname. */
export function entityOptionsForKind(kind, lists = {}) {
  const {
    contractors = [],
    suppliers = [],
    customers = [],
    mandants = [],
    otherContacts = [],
    finanzamtOffices = [],
  } = lists

  if (kind === 'subunternehmer') {
    return contractors.map((r) => ({
      value: r.id,
      label: [r.contractor_company, r.contractor_first_name, r.contractor_name].filter(Boolean).join(' · ') || r.id,
    }))
  }
  if (kind === 'lieferant') {
    return suppliers.map((r) => ({
      value: r.id,
      label: [r.company, r.name, r.first_name].filter(Boolean).join(' · ') || r.id,
    }))
  }
  if (kind === 'kunde') {
    return customers.map((r) => ({ value: r.id, label: r.company_name || r.id }))
  }
  if (kind === 'mandant') {
    return mandants.map((r) => ({ value: r.id, label: r.company_name || r.id }))
  }
  if (kind === 'other_contact') {
    return otherContacts.map((r) => ({ value: r.id, label: formatOtherContactLabel(r) }))
  }
  if (kind === 'finanzamt') {
    return finanzamtOffices.map((r) => ({
      value: r.id,
      label: [r.name, r.city].filter(Boolean).join(' · ') || r.id,
    }))
  }
  return []
}

export const PAYMENT_ENTITY_KIND_FILTER_OPTIONS = [
  { value: '', label: 'Alle' },
  { value: 'kunde', label: 'Kunde' },
  { value: 'lieferant', label: 'Lieferant' },
  { value: 'subunternehmer', label: 'Subunternehmer' },
  { value: 'mandant', label: 'Mandant' },
]
