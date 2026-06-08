import type { DocumentFormModule, FieldDef } from './types'

// Subtype-aware field labels. The base field set is shared; the per-subtype
// label overrides keep the form aligned with what the document actually shows.
export const TIMESHEET_SUBTYPES = ['tisoware', 'standard_a', 'standard_b'] as const
export type TimesheetSubtype = (typeof TIMESHEET_SUBTYPES)[number]

export const TIMESHEET_SUBTYPE_LABELS: Record<string, string> = {
  tisoware: 'Tisoware Monatsübersicht',
  standard_a: 'Stundennachweis (ASKB)',
  standard_b: 'Arbeitszeitnachweis (IFT)',
}

const BASE_FIELD_DEFS: Record<string, FieldDef> = {
  document_subtype: {
    key: 'document_subtype',
    label: 'Formattyp',
    type: 'select',
    options: TIMESHEET_SUBTYPES.map((value) => ({ value, label: TIMESHEET_SUBTYPE_LABELS[value] })),
  },
  // Multi-employee Tisoware block — rendered as the 'employees' fieldType
  // when document_subtype === 'tisoware'.  Falls back gracefully to hidden
  // when no employees array is present (standard_a / standard_b docs).
  employees: { key: 'employees', label: 'Mitarbeiter (Tisoware)', type: 'employees' },
  worker_entity_id: { key: 'worker_entity_id', label: 'Subunternehmer (Entität)', type: 'select' },
  worker_name: { key: 'worker_name', label: 'Mitarbeiter / Name', type: 'text' },
  period_start: { key: 'period_start', label: 'Zeitraum von', type: 'date' },
  period_end: { key: 'period_end', label: 'Zeitraum bis', type: 'date' },
  total_hours: { key: 'total_hours', label: 'Stunden gesamt', type: 'text' },
  lines: { key: 'lines', label: 'Datums-/Stundenzeilen', type: 'lines' },
  notes: { key: 'notes', label: 'Notizen', type: 'text' },
}

export const timesheetFormModule: DocumentFormModule = {
  docTypeCodes: ['subcontractor_timesheet', 'customer_timesheet', 'internal_timesheet', 'stundenzettel'],
  fieldOrder: [
    'document_subtype',
    'employees',
    'worker_entity_id',
    'worker_name',
    'period_start',
    'period_end',
    'total_hours',
    'lines',
    'notes',
  ],
  fieldDefs: BASE_FIELD_DEFS,
}

export default timesheetFormModule
