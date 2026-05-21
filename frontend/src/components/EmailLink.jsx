import { mailtoHref, normalizeEmail } from '../lib/emailLink'

export function EmailLink({ email, className = '', stopPropagation = false, children }) {
  const normalized = normalizeEmail(email)
  if (!normalized) {
    return <span className={className || 'text-text-muted'}>—</span>
  }
  const href = mailtoHref(normalized)
  return (
    <a
      href={href}
      className={className || 'text-accent underline hover:text-text-primary'}
      onClick={stopPropagation ? (event) => event.stopPropagation() : undefined}
    >
      {children || normalized}
    </a>
  )
}
