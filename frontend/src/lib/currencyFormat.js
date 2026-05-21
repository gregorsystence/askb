export function formatEuroDE(value) {
  return formatMoneyDE(value, 'EUR')
}

export function formatMoneyDE(value, currency = 'EUR') {
  if (value == null || value === '') return '—'
  const num = Number(value)
  if (!Number.isFinite(num)) return String(value)
  const code = String(currency || 'EUR').toUpperCase()
  const locale = code === 'PLN' ? 'pl-PL' : 'de-DE'
  return new Intl.NumberFormat(locale, { style: 'currency', currency: code }).format(num)
}

export function parseEuroInput(value) {
  return String(value ?? '').trim()
}

export function parseMoneyDE(value) {
  const trimmed = String(value ?? '').trim()
  if (!trimmed) return null
  let cleaned = trimmed.replace(/\u00a0/g, ' ')
  cleaned = cleaned.replace(/€/g, '').replace(/\s/g, '')
  cleaned = cleaned.replace(/eur/gi, '').replace(/euro/gi, '')
  cleaned = cleaned.replace(/[^0-9,.-]/g, '')
  if (!cleaned || cleaned === '-' || cleaned === '.' || cleaned === ',') return null
  if (cleaned.includes(',') && cleaned.includes('.')) {
    if (cleaned.lastIndexOf(',') > cleaned.lastIndexOf('.')) {
      cleaned = cleaned.replace(/\./g, '').replace(',', '.')
    } else {
      cleaned = cleaned.replace(/,/g, '')
    }
  } else {
    cleaned = cleaned.replace(',', '.')
  }
  const num = Number(cleaned)
  return Number.isFinite(num) ? num : null
}
