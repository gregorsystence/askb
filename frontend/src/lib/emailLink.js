export function normalizeEmail(value) {
  const text = String(value || '').trim()
  if (!text) return ''
  if (!text.includes('@')) return ''
  const domain = text.split('@').pop() || ''
  if (!domain.includes('.')) return ''
  return text
}

export function mailtoHref(email, { subject, body } = {}) {
  const normalized = normalizeEmail(email)
  if (!normalized) return ''
  const params = new URLSearchParams()
  if (subject) params.set('subject', subject)
  if (body) params.set('body', body)
  const query = params.toString()
  return query ? `mailto:${encodeURIComponent(normalized)}?${query}` : `mailto:${encodeURIComponent(normalized)}`
}
