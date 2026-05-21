function FieldInput({ field, value, onChange }) {
  const type = field.type === 'date' ? 'date' : field.type === 'money' ? 'number' : 'text'
  return (
    <label className="flex flex-col gap-1 text-xs">
      <span className="text-text-muted">{field.label || field.key}</span>
      <input
        className="askb-input"
        type={type}
        step={field.type === 'money' ? '0.01' : undefined}
        value={value ?? ''}
        onChange={(e) => onChange(field.key, e.target.value)}
      />
    </label>
  )
}

export function DynamicReclassifyForm({ fieldSchema = [], values = {}, onChange }) {
  if (!fieldSchema.length) {
    return <p className="text-xs text-text-muted">Keine Felder für diesen Dokumenttyp definiert.</p>
  }
  return (
    <div className="grid gap-3 md:grid-cols-2">
      {fieldSchema.map((field) => (
        <FieldInput
          key={field.key}
          field={field}
          value={values[field.key]}
          onChange={onChange}
        />
      ))}
    </div>
  )
}

export function InvoiceForm(props) {
  return <DynamicReclassifyForm {...props} />
}

export function ScheinForm(props) {
  return <DynamicReclassifyForm {...props} />
}

export function GenericDocumentForm(props) {
  return <DynamicReclassifyForm {...props} />
}
