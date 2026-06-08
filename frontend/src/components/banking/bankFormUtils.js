import { normalizeIban } from '../../lib/ibanUtils'

export function applyPrefillToForm(prev, prefill, locked = {}) {
  const next = { ...prev }
  for (const key of ['bankname', 'blz', 'iban', 'bic']) {
    if (locked[key]) continue
    const candidate = key === 'iban'
      ? normalizeIban(prefill?.[key] || prefill?.iban)
      : prefill?.[key]
    if (candidate && !next[key]) next[key] = candidate
  }
  if (!locked.account_holder_name && !next.account_holder_name && prefill?.account_holder_name_hint) {
    next.account_holder_name = prefill.account_holder_name_hint
  }
  return next
}

export function mergeFieldSources(prev, entries = []) {
  const next = { ...prev }
  for (const entry of entries) {
    const [key, source] = String(entry).split(':')
    if (key && source && !next[key]) next[key] = source
  }
  return next
}

export function mergePrefillFieldSources(prev, prefill) {
  if (!prefill) return prev
  let next = mergeFieldSources(prev, prefill.field_sources || [])
  if (prefill.bankname && !next.bankname) next = { ...next, bankname: 'openiban' }
  if (prefill.bic && !next.bic) next = { ...next, bic: 'openiban' }
  if (prefill.blz && !next.blz) next = { ...next, blz: 'openiban' }
  return next
}

export function resolveEntityIbanStatus({
  ibanForCheck,
  ibanCheck,
  existingGlobalAccountId,
  matchingEntityAccount,
}) {
  if (matchingEntityAccount) return 'match'
  if (ibanCheck?.matched_in_db || existingGlobalAccountId) return 'match'
  if (ibanCheck?.valid === false) return 'no_match'
  if (ibanForCheck) return 'pending'
  return 'no_match'
}
