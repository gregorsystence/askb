export type FieldType = 'text' | 'date' | 'money' | 'percent' | 'boolean' | 'json'

export type FieldDef = {
  key: string
  label?: string
  type?: FieldType
  hideWhenCurrency?: boolean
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
