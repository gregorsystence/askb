export function createFieldParsers({
  booleanFields = new Set(),
  moneyFields = new Set(),
  parseMoney = (value) => value,
} = {}) {
  const booleanSet = booleanFields instanceof Set ? booleanFields : new Set(booleanFields)
  const moneySet = moneyFields instanceof Set ? moneyFields : new Set(moneyFields)

  function parseFieldValue(field, value) {
    const trimmed = String(value ?? '').trim()
    if (!trimmed) return null
    if (booleanSet.has(field)) {
      return ['true', '1', 'yes', 'ja'].includes(trimmed.toLowerCase())
    }
    if (moneySet.has(field)) {
      const parsed = parseMoney(trimmed)
      return parsed == null ? null : parsed
    }
    return trimmed
  }

  return {
    booleanFields: booleanSet,
    moneyFields: moneySet,
    parseFieldValue,
  }
}
