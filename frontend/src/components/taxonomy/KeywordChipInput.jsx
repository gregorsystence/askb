import { useEffect, useMemo, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'

import { documentTaxonomyApi } from '../../lib/api'

/**
 * WordPress-tag-style keyword input: type a word, press Enter (or comma) to add
 * a chip, click the X to remove it. Suggestions come from the keyword vocabulary
 * (`/document-taxonomy/keywords`). Fully controlled via `value` (array of
 * keyword strings/slugs) + `onChange`.
 *
 * Standalone: only depends on documentTaxonomyApi. Drop-in for any form.
 */
export default function KeywordChipInput({ value = [], onChange, placeholder = 'Schlagwort + Enter', disabled = false }) {
  const [draft, setDraft] = useState('')
  const [open, setOpen] = useState(false)
  const inputRef = useRef(null)

  const chips = useMemo(() => (Array.isArray(value) ? value : []), [value])

  const { data: suggestions = [] } = useQuery({
    queryKey: ['keyword-suggest', draft],
    queryFn: () => documentTaxonomyApi.keywords({ q: draft, limit: 8 }),
    enabled: open && draft.trim().length >= 1,
    staleTime: 30_000,
  })

  useEffect(() => {
    if (!draft) setOpen(false)
  }, [draft])

  function addChip(raw) {
    const next = String(raw || '').trim()
    if (!next) return
    const exists = chips.some((c) => String(c).toLowerCase() === next.toLowerCase())
    if (!exists) onChange?.([...chips, next])
    setDraft('')
    setOpen(false)
    inputRef.current?.focus()
  }

  function removeChip(idx) {
    onChange?.(chips.filter((_, i) => i !== idx))
  }

  function handleKeyDown(e) {
    if (e.key === 'Enter' || e.key === ',') {
      e.preventDefault()
      addChip(draft)
    } else if (e.key === 'Backspace' && !draft && chips.length) {
      removeChip(chips.length - 1)
    }
  }

  const filteredSuggestions = suggestions.filter(
    (s) => !chips.some((c) => String(c).toLowerCase() === String(s.name).toLowerCase()),
  )

  return (
    <div className="relative">
      <div className="flex flex-wrap items-center gap-1 rounded border border-border-glow/50 bg-bg-base/30 px-2 py-1.5 focus-within:border-accent-soft">
        {chips.map((chip, idx) => (
          <span
            key={`${chip}-${idx}`}
            className="inline-flex items-center gap-1 rounded bg-accent-soft/20 px-2 py-0.5 text-xs text-text-primary"
          >
            {chip}
            {!disabled ? (
              <button
                type="button"
                className="text-text-muted hover:text-danger"
                onClick={() => removeChip(idx)}
                aria-label={`${chip} entfernen`}
              >
                ×
              </button>
            ) : null}
          </span>
        ))}
        <input
          ref={inputRef}
          className="min-w-[120px] flex-1 bg-transparent text-xs text-text-primary outline-none placeholder:text-text-muted"
          value={draft}
          disabled={disabled}
          placeholder={chips.length ? '' : placeholder}
          onChange={(e) => {
            setDraft(e.target.value)
            setOpen(true)
          }}
          onKeyDown={handleKeyDown}
          onFocus={() => draft && setOpen(true)}
          onBlur={() => setTimeout(() => setOpen(false), 150)}
        />
      </div>
      {open && filteredSuggestions.length > 0 ? (
        <ul className="absolute z-20 mt-1 max-h-48 w-full overflow-auto rounded border border-border-glow/50 bg-bg-elevated shadow-lg">
          {filteredSuggestions.map((s) => (
            <li key={s.id}>
              <button
                type="button"
                className="flex w-full items-center justify-between px-2 py-1 text-left text-xs text-text-primary hover:bg-accent-soft/15"
                onMouseDown={(e) => {
                  e.preventDefault()
                  addChip(s.name)
                }}
              >
                <span>{s.name}</span>
                <span className="text-[10px] text-text-muted">{s.usage_count}×</span>
              </button>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  )
}
