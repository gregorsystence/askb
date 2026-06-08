export type FieldType =
  | 'text'
  | 'textarea'
  | 'date'
  | 'money'
  | 'percent'
  | 'boolean'
  | 'json'
  | 'select'
  | 'lines'
  | 'readonly'
  | 'category'
  | 'keywords'

export type FieldOption = { value: string; label?: string }

export type FieldDef = {
  key: string
  label?: string
  type?: FieldType
  hideWhenCurrency?: boolean
  options?: FieldOption[]
}

export type FieldMeta = {
  source?: string
  confidence?: number
  validation_state?: string
}

export type DocumentFormModule = {
  docTypeCodes: string[]
  fieldOrder: string[]
  fieldDefs: Record<string, FieldDef>
  moneyFields?: Set<string>
  percentFields?: Set<string>
  booleanFields?: Set<string>
  readonlyFields?: Set<string>
  linesVariant?: 'order' | 'timesheet'
  labelForField?: (key: string, ctx?: { currency?: string }) => string
}

export type PrefillResponse = {
  document_type_code?: string
  prefill?: Record<string, unknown>
  field_meta?: Record<string, FieldMeta>
  required_missing?: string[]
  validation_flags?: string[]
  classification_source?: string
  cache_hit?: boolean
}
