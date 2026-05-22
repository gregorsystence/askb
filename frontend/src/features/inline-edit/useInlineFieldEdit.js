import { useCallback, useState } from 'react'
import { inlineFieldKey } from './inlineFieldKey'

const DEFAULT_STATE = { mode: 'view', draft: '', error: '' }

export function useInlineFieldEdit({
  onSave,
  parsers,
  savedFlashMs = 1200,
  formatError,
}) {
  const [fieldState, setFieldState] = useState({})

  const setFieldMode = useCallback((recordId, field, patch) => {
    const key = inlineFieldKey(recordId, field)
    setFieldState((prev) => ({ ...prev, [key]: { ...(prev[key] || DEFAULT_STATE), ...patch } }))
  }, [])

  const startEdit = useCallback((recordId, field, rawValue) => {
    setFieldMode(recordId, field, {
      mode: 'edit',
      draft: rawValue == null ? '' : String(rawValue),
      error: '',
    })
  }, [setFieldMode])

  const cancelEdit = useCallback((recordId, field) => {
    setFieldMode(recordId, field, { mode: 'view', draft: '', error: '' })
  }, [setFieldMode])

  const saveField = useCallback(
    async (recordId, field, rawValue) => {
      const key = inlineFieldKey(recordId, field)
      const state = fieldState[key] || DEFAULT_STATE
      const draft = state.draft ?? (rawValue == null ? '' : String(rawValue))
      setFieldMode(recordId, field, { mode: 'saving', error: '' })
      try {
        const parsed = parsers.parseFieldValue(field, draft)
        await onSave({ recordId, field, value: parsed, draft })
        setFieldMode(recordId, field, { mode: 'saved', error: '' })
        window.setTimeout(() => {
          setFieldMode(recordId, field, { mode: 'view', error: '' })
        }, savedFlashMs)
      } catch (err) {
        const message = formatError ? formatError(err) : err?.message || 'Speichern fehlgeschlagen'
        setFieldMode(recordId, field, { mode: 'error', error: message })
      }
    },
    [fieldState, formatError, onSave, parsers, savedFlashMs, setFieldMode],
  )

  const getFieldState = useCallback(
    (recordId, field) => fieldState[inlineFieldKey(recordId, field)] || DEFAULT_STATE,
    [fieldState],
  )

  const resetAllFields = useCallback(() => {
    setFieldState({})
  }, [])

  return {
    fieldState,
    getFieldState,
    setFieldMode,
    startEdit,
    cancelEdit,
    saveField,
    resetAllFields,
    parsers,
  }
}
