export function looksLikeHtml(value) {
  const raw = String(value || '').trim()
  if (!raw) return false
  const lower = raw.toLowerCase()
  return lower.includes('<p') || lower.includes('<br') || lower.includes('<ul') || lower.includes('<li')
}

export function renderNotesHtml(value) {
  const raw = String(value || '').trim()
  if (!raw) return null
  if (looksLikeHtml(raw)) return raw
  return raw
    .split(/\n+/)
    .filter(Boolean)
    .filter((line) => !/^\s*source=mail_stage\b/i.test(line) && !/\brow=[0-9a-f-]{36}\b/i.test(line))
    .map((line) => `<p>${line.replace(/</g, '&lt;').replace(/>/g, '&gt;')}</p>`)
    .join('')
}

export function NotesBlock({ label = 'Notizen', value, className = '' }) {
  const html = renderNotesHtml(value)
  if (!html) {
    return (
      <div className={className}>
        <p className="text-xs uppercase tracking-[0.16em] text-text-muted">{label}</p>
        <p className="mt-1 text-sm text-text-muted">—</p>
      </div>
    )
  }
  return (
    <div className={className}>
      <p className="text-xs uppercase tracking-[0.16em] text-text-muted">{label}</p>
      <div
        className="prose-notes mt-2 space-y-1 text-sm leading-relaxed text-text-primary [&_a]:text-accent [&_a]:underline [&_p+p]:mt-2 [&_strong]:text-text-primary"
        dangerouslySetInnerHTML={{ __html: html }}
      />
    </div>
  )
}
