import { parseMoneyDE, formatMoneyDE } from '../../lib/currencyFormat'

export function invoiceFieldStatusClass(state?: string) {
  if (state === 'filled') return 'rounded px-1.5 py-0.5 text-[10px] bg-success/20 text-success'
  if (state === 'invalid') return 'rounded px-1.5 py-0.5 text-[10px] bg-danger/20 text-danger'
  if (state === 'needs_review') return 'rounded px-1.5 py-0.5 text-[10px] bg-warning/20 text-warning'
  return 'rounded px-1.5 py-0.5 text-[10px] bg-bg-base/40 text-text-muted'
}

export function partySourceLabel(source?: string) {
  const map: Record<string, string> = {
    db_contractor: 'SU-DB',
    db_entity: 'DB',
    db_mandant_validated: 'Mandant-DB',
    db_mandant: 'Mandant-DB',
    db_mandant_contact_default: 'Kontakt-DB',
    db_mandant_contact_validated: 'Kontakt-DB',
    engine: 'Engine',
    filename_hint: 'Dateiname',
    ocr: 'OCR',
    auto: 'Text',
    llm: 'LLM',
  }
  return map[String(source || '').trim()] || source || 'manual'
}

export function formatMoneyField(value: unknown, currency = 'EUR') {
  if (value == null || value === '') return ''
  const parsed = parseMoneyDE(value)
  if (parsed == null) return String(value)
  return formatMoneyDE(parsed, currency)
}

export function formatPercentField(value: unknown) {
  if (value == null || value === '') return ''
  const cleaned = String(value).replace(/[€zł\s]/g, '').trim()
  const parsed = parseMoneyDE(cleaned)
  if (parsed == null) return cleaned
  if (Math.abs(parsed - Math.round(parsed)) < 0.0001) return String(Math.round(parsed))
  return String(parsed).replace('.', ',')
}

export function invoiceMoneyLabel(fieldKey: string, labels: Record<string, string>, currency = 'EUR') {
  const code = String(currency || 'EUR').toUpperCase()
  const dynamic: Record<string, string> = {
    value_net_euro: code === 'PLN' ? 'Netto PLN' : 'Netto EUR',
    value_vat_euro: code === 'PLN' ? 'USt PLN' : 'USt EUR',
    value_vat_percent: 'USt %',
    value_gross_euro: code === 'PLN' ? 'Brutto PLN' : 'Brutto EUR',
  }
  return dynamic[fieldKey] || labels[fieldKey] || fieldKey
}
