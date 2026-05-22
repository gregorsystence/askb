/**
 * Reusable click-to-edit field for quick corrections in data tables/forms.
 * Use with `useInlineFieldEdit` + `createFieldParsers` for save logic.
 */
export function InlineEditField({
  editor,
  recordId,
  field,
  label,
  value,
  readOnly = false,
  formatDisplay,
  renderDisplay,
  saveOnBlur = false,
  inputClassName = 'askb-input mt-1 h-9',
  hint = 'Enter speichern · Esc abbrechen',
}) {
  const state = editor.getFieldState(recordId, field)
  const active = state.mode === 'edit' || state.mode === 'error'
  const saving = state.mode === 'saving'
  const saved = state.mode === 'saved'

  const shown =
    formatDisplay != null
      ? formatDisplay(value)
      : value == null || value === ''
        ? '—'
        : String(value)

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
          <input
            className={inputClassName}
            autoFocus
            value={state.draft ?? ''}
            disabled={saving}
            onChange={(event) => editor.setFieldMode(recordId, field, { draft: event.target.value })}
            onBlur={() => {
              if (saveOnBlur && !saving) {
                editor.saveField(recordId, field, value)
              }
            }}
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
          />
          {state.error ? (
            <p className="mt-1 text-[11px] text-danger">{state.error}</p>
          ) : (
            <p className="mt-1 text-[10px] text-text-muted">{hint}</p>
          )}
        </>
      ) : renderDisplay ? (
        <button
          type="button"
          className="mt-1 w-full text-left text-sm text-text-primary hover:text-accent"
          onClick={() => editor.startEdit(recordId, field, value)}
        >
          {renderDisplay(value, shown)}
        </button>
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
