import type { DocumentFormModule } from './types'

const FIELD_ORDER = ['document_number', 'issuer_name', 'issue_date', 'valid_from', 'valid_until', 'notes']

export const subscheinFormModule: DocumentFormModule = {
  docTypeCodes: [
    'a1',
    'a1_certificate',
    'stapler_certificate',
    'forklift_license',
    'lift_certificate',
    'lift_platform_license',
    'welder_certificate',
    'welder_pass',
    'insurance',
    'insurance_certificate',
    'tax_certificate',
    'subschein',
    'su_scheine',
    'certificate',
    'pass',
    'nachweis',
    'first_aid_certificate',
    'trade_registration',
    'other_proof',
  ],
  fieldOrder: FIELD_ORDER,
  fieldDefs: {
    document_number: { key: 'document_number', label: 'Schein-Nr.', type: 'text' },
    issuer_name: { key: 'issuer_name', label: 'Aussteller', type: 'text' },
    issue_date: { key: 'issue_date', label: 'Ausstellungsdatum', type: 'date' },
    valid_from: { key: 'valid_from', label: 'Gültig ab', type: 'date' },
    valid_until: { key: 'valid_until', label: 'Gültig bis', type: 'date' },
    notes: { key: 'notes', label: 'Notizen', type: 'text' },
  },
}
