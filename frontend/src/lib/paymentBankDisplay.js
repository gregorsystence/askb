/** Short display labels for payment list bank columns (N26, DKB, …). */

export function shortBankName(bankname) {
  const raw = String(bankname || '').trim()
  if (!raw) return '—'
  const upper = raw.toUpperCase()
  if (upper.includes('N26')) return 'N26'
  if (upper.includes('DKB')) return 'DKB'
  if (upper.includes('POSTBANK')) return 'Postbank'
  if (upper.includes('SPARKASSE')) return 'Sparkasse'
  if (upper.includes('SANTANDER')) return 'Santander'
  if (upper.includes('ING')) return 'ING'
  if (upper.includes('VOLKSBANK')) return 'Volksbank'
  const first = raw.split(/\s+/)[0]
  return first.length > 14 ? `${first.slice(0, 12)}…` : first
}

export function shortHouseBankLabel(row) {
  const display = row?.own_bank_display
  if (display?.bankname) return shortBankName(display.bankname)
  const ownIban = String(row?.own_iban || '').replace(/\s/g, '').toUpperCase()
  if (ownIban.startsWith('DE') && ownIban.length >= 20) {
    // Heuristic: no display — leave dash unless we can infer from mandant context later.
  }
  const holder = String(row?.own_account_holder || display?.account_holder_name || '').trim()
  if (holder) return shortBankName(holder)
  return '—'
}
