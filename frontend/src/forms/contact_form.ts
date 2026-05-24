import type { DocumentFormModuleLike } from './types'

/** Must match backend/app/forms/add_contact_data.py FIELD_ORDER exactly. */
export const FIELD_ORDER = [
  'owner_kind',
  'owner_id',
  'contact_type',
  'contact_id',
  'firstname',
  'lastname',
  'email',
  'phone',
  'street',
  'plz',
  'city',
  'tax_id',
]

const LABELS: Record<string, string> = {
  owner_kind: 'Entitätstyp',
  owner_id: 'Entitäts-ID',
  contact_type: 'Kontakttyp',
  contact_id: 'Kontakt-ID',
  firstname: 'Vorname',
  lastname: 'Nachname',
  email: 'E-Mail',
  phone: 'Telefon',
  street: 'Strasse',
  plz: 'PLZ',
  city: 'Ort',
  tax_id: 'Steuernummer',
}

export const FORM_CODE = 'add_contact_data'

export const contactFormModule: DocumentFormModuleLike = {
  docTypeCodes: [],
  fieldOrder: FIELD_ORDER,
  fieldDefs: Object.fromEntries(
    FIELD_ORDER.map((key) => [key, { key, label: LABELS[key] || key }]),
  ),
  moneyFields: new Set(),
  percentFields: new Set(),
  booleanFields: new Set(),
  labelForField: (key) => LABELS[key] || key,
}
