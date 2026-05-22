export function InlineEditSelectField({
  editor,
  recordId,
  field,
  label,
  value,
  options,
  formatDisplay,
  readOnly = false,
}) {
  const state = editor.getFieldState(recordId, field)
  const active = state.mode === 'edit' || state.mode === 'error'
  const saving = state.mode === 'saving'
  const saved = state.mode === 'saved'
  const shown = formatDisplay ? formatDisplay(value) : value || '—'

  if (readOnly) {
    return (
      <div className="rounded border border-border-glow/40 p-2">
        <p className="text-[10px] uppercase tracking-[0.12em] text-text-muted">{label}</p>
        <p className="mt-1 text-sm text-text-primary">{shown}</p>
      </div>
    )
  }

  return (
    <div className="rounded border border-border-glow/40 p-2">
      <p className="text-[10px] uppercase tracking-[0.12em] text-text-muted">{label}</p>
      {active ? (
        <>
          <select
            className="askb-input mt-1 h-9"
            autoFocus
            value={state.draft ?? value ?? ''}
            disabled={saving}
            onChange={(event) => {
              editor.setFieldMode(recordId, field, { draft: event.target.value })
              editor.saveField(recordId, field, value)
            }}
            onKeyDown={(event) => {
              event.stopPropagation()
              if (event.key === 'Escape') {
                event.preventDefault()
                editor.cancelEdit(recordId, field)
              }
            }}
          >
            <option value="">—</option>
            {options.map((opt) => (
              <option key={opt.value} value={opt.value}>
                {opt.label}
              </option>
            ))}
          </select>
          {state.error ? <p className="mt-1 text-[11px] text-danger">{state.error}</p> : null}
        </>
      ) : (
        <button
          type="button"
          className={`mt-1 w-full text-left text-sm hover:text-accent ${saved ? 'text-emerald-400' : 'text-text-primary'}`}
          onClick={() => editor.startEdit(recordId, field, value)}
        >
          {shown}
        </button>
      )}
    </div>
  )
}
