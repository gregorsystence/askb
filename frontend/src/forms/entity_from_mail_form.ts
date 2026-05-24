import type { DocumentFormModuleLike } from './types'

/** Must match backend/app/forms/add_entity_from_mail.py FIELD_ORDER exactly. */
export const FIELD_ORDER = [
  'entity_kind',
  'company_name',
  'contact_firstname',
  'contact_lastname',
  'email',
  'phone',
  'street',
  'postal_code',
  'city',
]

const LABELS: Record<string, string> = {
  entity_kind: 'Entitätstyp',
  company_name: 'Firma',
  contact_firstname: 'Vorname',
  contact_lastname: 'Nachname',
  email: 'E-Mail',
  phone: 'Telefon',
  street: 'Strasse',
  postal_code: 'PLZ',
  city: 'Ort',
}

export const FORM_CODE = 'add_entity_from_mail'

export const entityFromMailFormModule: DocumentFormModuleLike = {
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
