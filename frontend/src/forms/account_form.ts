import type { DocumentFormModuleLike } from './types'

/** Must match backend/app/forms/add_account_data.py FIELD_ORDER exactly. */
export const FIELD_ORDER = [
  'owner_kind',
  'owner_id',
  'bankname',
  'blz',
  'iban',
  'bic',
  'account_holder_name',
]

const LABELS: Record<string, string> = {
  owner_kind: 'Entitätstyp',
  owner_id: 'Entitäts-ID',
  bankname: 'Bankname',
  blz: 'BLZ',
  iban: 'IBAN',
  bic: 'BIC',
  account_holder_name: 'Kontoinhaber',
}

export const FORM_CODE = 'add_account_data'

export const accountFormModule: DocumentFormModuleLike = {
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
