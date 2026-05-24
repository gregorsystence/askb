import { invoiceFieldStatusClass, partySourceLabel, formatMoneyField, formatPercentField } from './formUtils'

export function DocumentFormRenderer({
  module,
  values = {},
  fieldMeta = {},
  currency = 'EUR',
  onChange,
  onBlurField,
  readOnly = false,
  visibleKeys = null,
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
  const invoiceCurrency = String(currency || values.currency || 'EUR').toUpperCase()

  return (
    <div className="grid gap-2 md:grid-cols-2">
      {keys.map((key) => {
        const value = values[key]
        const meta = fieldMeta[key] || {}
        const state = meta.validation_state || (String(value ?? '').trim() ? 'filled' : 'empty')
        const isMoney = moneyFields.has(key)
        const isPercent = percentFields.has(key)
        const isBoolean = booleanFields.has(key) || key === 'tax_exchange'
        const selectOptions = Array.isArray(meta.options) ? meta.options : null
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
  )
}

export { formatMoneyField, formatPercentField }
