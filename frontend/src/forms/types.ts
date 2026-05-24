export type FormFieldType =
  | 'text'
  | 'number'
  | 'money'
  | 'percent'
  | 'boolean'
  | 'date'
  | 'select'
  | 'readonly'

export type FormFieldDef = {
  key: string
  label_de: string
  type: FormFieldType
  required?: boolean
  db_table?: string | null
  db_column?: string | null
}

export type FormSchema = {
  form_code: string
  fields: FormFieldDef[]
}

export type DocumentFormModuleLike = {
  docTypeCodes: string[]
  fieldOrder: string[]
  fieldDefs: Record<string, { key: string; label: string }>
  moneyFields?: Set<string>
  percentFields?: Set<string>
  booleanFields?: Set<string>
  labelForField?: (key: string, ctx?: Record<string, unknown>) => string
}
