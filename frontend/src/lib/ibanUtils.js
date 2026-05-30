/** Client-side IBAN normalize + quick DE parse (server prefill is authoritative). */
export function normalizeIban(value) {
  return String(value || '').replace(/[\s-]+/g, '').toUpperCase()
}

/** Display IBAN in 4-character groups (e.g. DE75 5002 0200 1208 01). */
export function formatIbanDisplay(value) {
  const cleaned = normalizeIban(value)
  if (!cleaned) return ''
  return cleaned.replace(/(.{4})/g, '$1 ').trim()
}

export function parseDeIbanClient(iban) {
  const cleaned = normalizeIban(iban)
  if (!cleaned) return { valid: false, blz: '', accountNumber: '' }
  if (!cleaned.startsWith('DE') || cleaned.length !== 22) {
    return { valid: cleaned.length >= 15, blz: '', accountNumber: '', country: cleaned.slice(0, 2) }
  }
  return {
    valid: true,
    country: 'DE',
    blz: cleaned.slice(4, 12),
    accountNumber: cleaned.slice(12, 22).replace(/^0+/, '') || cleaned.slice(12, 22),
  }
}
