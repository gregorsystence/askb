import type { DocumentFormModuleLike } from './types'

/** Must match backend/app/forms/schein_data.py FIELD_ORDER exactly. */
export const FIELD_ORDER = [
  'document_type_code',
  'document_number',
  'issuer_name',
  'issue_date',
  'valid_from',
  'valid_until',
  'notes',
  'entity_kind',
  'entity_id',
  'contact_id',
  'contact_type',
]

const LABELS: Record<string, string> = {
  document_type_code: 'Dokumenttyp',
  document_number: 'Schein-Nr.',
  issuer_name: 'Aussteller',
  issue_date: 'Ausstellungsdatum',
  valid_from: 'Gültig ab',
  valid_until: 'Gültig bis',
  notes: 'Notizen',
  entity_kind: 'Entität',
  entity_id: 'Entitäts-ID',
  contact_id: 'Kontakt-ID',
  contact_type: 'Kontakttyp',
}

export const FORM_CODE = 'subschein'

export const subscheinFormModule: DocumentFormModuleLike = {
  docTypeCodes: [
    'a1',
    'first_aid_certificate',
    'trade_registration',
    'tax_certificate',
    'insurance',
    'forklift_license',
    'lift_platform_license',
    'welder_pass',
    'subschein',
    'other_proof',
  ],
  fieldOrder: FIELD_ORDER,
  fieldDefs: Object.fromEntries(
    FIELD_ORDER.map((key) => [key, { key, label: LABELS[key] || key }]),
  ),
  moneyFields: new Set(),
  percentFields: new Set(),
  booleanFields: new Set(),
  labelForField: (key) => LABELS[key] || key,
}
