export const SOURCE_LABELS = {
  iban_parse: 'IBAN',
  banking_accounts_db: 'DB',
  entity_banking_account: 'Entität-DB',
  invoice_text: 'Rechnung',
  openiban: 'OpenIBAN',
  blz_hint: 'BLZ-Katalog',
  bic_hint: 'BIC',
  bb: 'BB',
  csv: 'CSV',
  suggested: 'Matcher',
  hint: 'Vorschlag',
}

export function readableError(err) {
  const detail = err?.response?.data?.detail
  if (typeof detail === 'string' && detail.trim()) return detail
  if (Array.isArray(detail)) return detail.map((row) => row?.msg || String(row)).join(' · ')
  return err?.message || 'Speichern fehlgeschlagen'
}

export function sourceLabel(source) {
  return SOURCE_LABELS[source] || source || ''
}
