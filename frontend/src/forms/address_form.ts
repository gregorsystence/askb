import type { DocumentFormModuleLike } from './types'

/** Must match backend/app/forms/add_address_data.py FIELD_ORDER exactly. */
export const FIELD_ORDER = [
  'owner_kind',
  'owner_id',
  'street',
  'house_number',
  'postal_code',
  'city',
  'country',
]

const LABELS: Record<string, string> = {
  owner_kind: 'Entitätstyp',
  owner_id: 'Entitäts-ID',
  street: 'Straße',
  house_number: 'Hausnr.',
  postal_code: 'PLZ',
  city: 'Ort',
  country: 'Land',
}

export const FORM_CODE = 'add_address_data'

export const addressFormModule: DocumentFormModuleLike = {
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
