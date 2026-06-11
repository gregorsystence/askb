import type { DocumentFormModuleLike } from './types'

const LABELS: Record<string, string> = {
  sheet_no: 'Blatt-Nr. (Sheet No.)',
  revision_no: 'Revisions-Nr. (Revision No.)',
  project_ref: 'Projektbezeichnung (Sheet Name)',
  issue_date: 'Blattdatum (Sheet Date)',
  notes: 'Notizen',
}

/** Must match backend/app/forms/plan_data.py FIELD_ORDER exactly. */
export const FIELD_ORDER = [
  'sheet_no',
  'revision_no',
  'project_ref',
  'issue_date',
  'notes',
]

export const planFormModule: DocumentFormModuleLike = {
  docTypeCodes: ['construction_plan'],
  fieldOrder: FIELD_ORDER,
  fieldDefs: Object.fromEntries(
    FIELD_ORDER.map((key) => [key, { key, label: LABELS[key] || key }]),
  ),
  moneyFields: new Set<string>(),
  percentFields: new Set<string>(),
}

export const FORM_CODE = 'construction_plan'
