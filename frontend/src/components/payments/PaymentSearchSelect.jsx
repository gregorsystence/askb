import { useMemo, useState } from 'react'

export function PaymentSearchSelect({
  options = [],
  value,
  onChange,
  placeholder = 'Suchen…',
  disabled = false,
}) {
  const [query, setQuery] = useState('')
  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase()
    if (!q) return options.slice(0, 80)
    return options.filter((opt) => String(opt.label || '').toLowerCase().includes(q)).slice(0, 80)
  }, [options, query])

  const selected = options.find((opt) => String(opt.value) === String(value))

  return (
    <div className="relative">
      <input
        className="askb-input w-full text-xs"
        placeholder={selected?.label || placeholder}
        value={query}
        onChange={(e) => setQuery(e.target.value)}
        disabled={disabled}
      />
      {query && (
        <ul className="absolute z-20 mt-1 max-h-40 w-full overflow-y-auto rounded border border-border-glow/50 bg-bg-base shadow-lg">
          {filtered.length === 0 && <li className="px-2 py-1 text-xs text-text-muted">Keine Treffer</li>}
          {filtered.map((opt) => (
            <li key={opt.value}>
              <button
                type="button"
                className="block w-full px-2 py-1 text-left text-xs hover:bg-accent/20"
                onClick={() => {
                  onChange?.(opt.value)
                  setQuery('')
                }}
              >
                {opt.label}
              </button>
            </li>
          ))}
        </ul>
      )}
      {selected && !query && (
        <p className="mt-0.5 truncate text-[10px] text-text-muted" title={selected.label}>
          {selected.label}
        </p>
      )}
    </div>
  )
}
