export function InlineEditDateField({ editor, recordId, field, label, value, readOnly = false }) {
  const state = editor.getFieldState(recordId, field)
  const active = state.mode === 'edit' || state.mode === 'error'
  const saving = state.mode === 'saving'
  const saved = state.mode === 'saved'
  const iso = value ? String(value).split('T')[0] : ''

  if (readOnly) {
    return (
      <div className="rounded border border-border-glow/40 p-2">
        <p className="text-[10px] uppercase tracking-[0.12em] text-text-muted">{label}</p>
        <p className="mt-1 text-sm text-text-primary">
          {iso ? iso.split('-').reverse().join('.') : '—'}
        </p>
      </div>
    )
  }

  return (
    <div className="rounded border border-border-glow/40 p-2">
      <p className="text-[10px] uppercase tracking-[0.12em] text-text-muted">{label}</p>
      {active ? (
        <>
          <input
            type="date"
            className="askb-input mt-1 h-9"
            autoFocus
            value={state.draft ?? iso}
            disabled={saving}
            onChange={(event) => editor.setFieldMode(recordId, field, { draft: event.target.value })}
            onKeyDown={(event) => {
              event.stopPropagation()
              if (event.key === 'Enter') {
                event.preventDefault()
                editor.saveField(recordId, field, value)
              }
              if (event.key === 'Escape') {
                event.preventDefault()
                editor.cancelEdit(recordId, field)
              }
            }}
            onBlur={() => {
              if (!saving) editor.saveField(recordId, field, value)
            }}
          />
          {state.error ? (
            <p className="mt-1 text-[11px] text-danger">{state.error}</p>
          ) : (
            <p className="mt-1 text-[10px] text-text-muted">Enter speichern · Esc abbrechen</p>
          )}
        </>
      ) : (
        <button
          type="button"
          className={`mt-1 w-full text-left text-sm hover:text-accent ${saved ? 'text-emerald-400' : 'text-text-primary'}`}
          onClick={() => editor.startEdit(recordId, field, iso)}
        >
          {iso ? iso.split('-').reverse().join('.') : '—'}
        </button>
      )}
    </div>
  )
}
