/** Traffic-light indicator for matching field status. */
export function MatchTrafficLight({ status }) {
  const normalized = String(status || 'pending').toLowerCase()
  const color =
    normalized === 'match'
      ? 'bg-emerald-500'
      : normalized === 'no_match'
        ? 'bg-rose-500'
        : 'bg-amber-400'
  const label =
    normalized === 'match' ? 'Treffer' : normalized === 'no_match' ? 'Kein Treffer' : 'Offen'
  return (
    <span className="inline-flex items-center gap-1.5 text-xs text-text-muted" title={label}>
      <span className={`inline-block h-2.5 w-2.5 rounded-full ${color}`} aria-hidden />
      <span className="sr-only">{label}</span>
    </span>
  )
}
