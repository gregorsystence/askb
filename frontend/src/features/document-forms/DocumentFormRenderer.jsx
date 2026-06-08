import { invoiceFieldStatusClass, partySourceLabel, formatMoneyField, formatPercentField } from './formUtils'
import { TimesheetLinesEditor, TimesheetEmployeesEditor } from './TimesheetLinesEditor'
import { OrderLinesEditor } from './OrderLinesEditor'
import CategorySelect from '../../components/taxonomy/CategorySelect'
import KeywordChipInput from '../../components/taxonomy/KeywordChipInput'

export function DocumentFormRenderer({
  module,
  values = {},
  fieldMeta = {},
  currency = 'EUR',
  onChange,
  onBlurField,
  readOnly = false,
  visibleKeys = null,
  badges = null,
}) {
  const order = visibleKeys?.length
    ? module.fieldOrder.filter((key) => visibleKeys.includes(key))
    : module.fieldOrder.filter((key) => key in values || !visibleKeys)

  const keys = order.filter((key) => {
    if (key === 'currency') return false
    if (visibleKeys) return visibleKeys.includes(key)
    return key in values
  })

  if (!keys.length) {
    keys.push(...module.fieldOrder)
  }

  const moneyFields = module.moneyFields || new Set()
  const percentFields = module.percentFields || new Set()
  const booleanFields = module.booleanFields || new Set()
  const readonlyFields = module.readonlyFields || new Set()
  const invoiceCurrency = String(currency || values.currency || 'EUR').toUpperCase()

  return (
    <div className="flex flex-col gap-3">
      {Array.isArray(badges) && badges.length > 0 ? (
        <div className="flex flex-wrap items-center gap-1.5">
          {badges.map((b, idx) => (
            <span
              key={`${b.label}-${idx}`}
              className={`inline-flex items-center rounded-full px-2 py-0.5 text-[10px] font-medium ${b.tone === 'green' ? 'bg-emerald-100 text-emerald-700' : b.tone === 'amber' ? 'bg-amber-100 text-amber-700' : 'bg-slate-100 text-slate-600'}`}
            >
              {b.label}
            </span>
          ))}
        </div>
      ) : null}
      <div className="grid gap-2 md:grid-cols-2">
      {keys.map((key) => {
        const value = values[key]
        const meta = fieldMeta[key] || {}
        const fieldType = module.fieldDefs?.[key]?.type
        const labelText = module.labelForField?.(key, { currency: invoiceCurrency })
          || module.fieldDefs[key]?.label
          || key
        if (fieldType === 'readonly' || readonlyFields.has(key)) {
          const textValue = String(value ?? '')
          return (
            <div key={key} className="flex flex-col gap-1 md:col-span-2">
              <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">{labelText}</span>
              <textarea
                className="askb-input min-h-[80px] font-mono text-xs"
                readOnly
                value={textValue}
              />
            </div>
          )
        }
        if (fieldType === 'employees') {
          const empList = Array.isArray(value) ? value : []
          if (!empList.length) return null  // hide when no employees (non-tisoware docs)
          return (
            <div key={key} className="flex flex-col gap-1 md:col-span-2">
              <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">{labelText}</span>
              <TimesheetEmployeesEditor
                value={empList}
                readOnly={readOnly}
                onChange={(next) => onChange?.(key, next)}
              />
            </div>
          )
        }
        if (fieldType === 'lines') {
          const LinesEditor = module.linesVariant === 'order' ? OrderLinesEditor : TimesheetLinesEditor
          return (
            <div key={key} className="flex flex-col gap-1 md:col-span-2">
              <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">{labelText}</span>
              <LinesEditor
                value={Array.isArray(value) ? value : []}
                readOnly={readOnly}
                onChange={(next) => onChange?.(key, next)}
              />
            </div>
          )
        }
        if (fieldType === 'category') {
          return (
            <div key={key} className="flex flex-col gap-1 md:col-span-2">
              <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">{labelText}</span>
              <CategorySelect value={value || ''} disabled={readOnly} onChange={(next) => onChange?.(key, next)} />
            </div>
          )
        }
        if (fieldType === 'keywords') {
          return (
            <div key={key} className="flex flex-col gap-1 md:col-span-2">
              <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">{labelText}</span>
              <KeywordChipInput
                value={Array.isArray(value) ? value : []}
                disabled={readOnly}
                onChange={(next) => onChange?.(key, next)}
              />
            </div>
          )
        }
        if (fieldType === 'textarea') {
          return (
            <div key={key} className="flex flex-col gap-1 md:col-span-2">
              <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">{labelText}</span>
              <textarea
                className="askb-input min-h-[72px] text-xs"
                disabled={readOnly}
                value={String(value ?? '')}
                onChange={(e) => onChange?.(key, e.target.value)}
                onBlur={() => onBlurField?.(key)}
              />
            </div>
          )
        }
        const state = meta.validation_state || (String(value ?? '').trim() ? 'filled' : 'empty')
        const isMoney = moneyFields.has(key)
        const isPercent = percentFields.has(key)
        const isBoolean = booleanFields.has(key) || key === 'tax_exchange'
        const fieldDefOptions = module.fieldDefs?.[key]?.options
        const selectOptions = Array.isArray(meta.options)
          ? meta.options
          : (Array.isArray(fieldDefOptions) ? fieldDefOptions : null)
        const label = module.labelForField?.(key, { currency: invoiceCurrency })
          || module.fieldDefs[key]?.label
          || key

        return (
          <label key={key} className="flex flex-col gap-1">
            <div className="flex items-center justify-between gap-2">
              <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">{label}</span>
              <span className={invoiceFieldStatusClass(state)}>
                {state} / {partySourceLabel(meta.source)} / {meta.confidence ?? 0}
              </span>
            </div>
            {isBoolean ? (
              <select
                className="askb-input"
                disabled={readOnly}
                value={value === true ? 'true' : value === false ? 'false' : ''}
                onChange={(e) => {
                  if (!onChange) return
                  const v = e.target.value
                  onChange(key, v === 'true' ? true : v === 'false' ? false : '')
                }}
              >
                <option value="">—</option>
                <option value="true">true</option>
                <option value="false">false</option>
              </select>
            ) : selectOptions?.length ? (
              <select
                className="askb-input"
                disabled={readOnly}
                value={String(value ?? '')}
                onChange={(e) => onChange?.(key, e.target.value)}
              >
                <option value="">—</option>
                {selectOptions.map((opt) => (
                  <option key={String(opt.value)} value={String(opt.value)}>
                    {opt.label || opt.value}
                  </option>
                ))}
              </select>
            ) : (
              <input
                className="askb-input"
                disabled={readOnly}
                value={String(value ?? '')}
                type="text"
                inputMode={isMoney || isPercent ? 'decimal' : undefined}
                placeholder={
                  isMoney
                    ? (invoiceCurrency === 'PLN' ? '34.560,00 zł' : '34.560,00 €')
                    : isPercent
                      ? '19'
                      : undefined
                }
                onChange={(e) => onChange?.(key, e.target.value)}
                onBlur={() => {
                  if (!onBlurField) return
                  onBlurField(key)
                }}
              />
            )}
          </label>
        )
      })}
      </div>
    </div>
  )
}

export { formatMoneyField, formatPercentField }
