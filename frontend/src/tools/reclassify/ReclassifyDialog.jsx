import { useEffect, useMemo, useState } from 'react'
import { useMutation } from '@tanstack/react-query'
import { resolveReclassifyFormComponent } from './formRegistry'
import { ReclassifyStepSelects } from './ReclassifyStepSelects'
import { reclassifyApi } from './reclassifyApi'

function readableError(err) {
  const detail = err?.response?.data?.detail
  if (typeof detail === 'string') return detail
  if (detail && typeof detail === 'object') return JSON.stringify(detail)
  return err?.message || 'unbekannt'
}

export function ReclassifyDialog({
  open,
  onClose,
  scope,
  targetId,
  title = 'Neuklassifizieren',
  subtitle = '',
  initialDocumentTypeCode = '',
  initialEntityKind = 'unknown',
  initialPrematchEntityId = '',
  initialPrematchLabel = '',
  onApplied,
}) {
  const [documentTypeCode, setDocumentTypeCode] = useState(initialDocumentTypeCode || '')
  const [entityKind, setEntityKind] = useState(initialEntityKind || 'unknown')
  const [prematchEntityId, setPrematchEntityId] = useState(initialPrematchEntityId || '')
  const [prematchLabel, setPrematchLabel] = useState(initialPrematchLabel || '')
  const [fieldValues, setFieldValues] = useState({})
  const [preview, setPreview] = useState(null)
  const [notice, setNotice] = useState('')

  useEffect(() => {
    if (!open) return
    setDocumentTypeCode(initialDocumentTypeCode || '')
    setEntityKind(initialEntityKind || 'unknown')
    setPrematchEntityId(initialPrematchEntityId || '')
    setPrematchLabel(initialPrematchLabel || '')
    setFieldValues({})
    setPreview(null)
    setNotice('')
  }, [open, targetId, initialDocumentTypeCode, initialEntityKind, initialPrematchEntityId, initialPrematchLabel])

  const previewMutation = useMutation({
    mutationFn: () =>
      reclassifyApi.preview({
        scope,
        target_id: targetId,
        document_type_code: documentTypeCode,
        entity_kind: entityKind,
        prematch_entity_id: prematchEntityId || null,
        prematch_label: prematchLabel || null,
        fields: fieldValues,
      }),
    onSuccess: (data) => {
      setPreview(data)
      setFieldValues(data?.steps?.accepted_fields || {})
      setNotice('Vorschau geladen.')
    },
    onError: (err) => setNotice(`Vorschau Fehler: ${readableError(err)}`),
  })

  const applyMutation = useMutation({
    mutationFn: () =>
      reclassifyApi.apply({
        scope,
        target_id: targetId,
        document_type_code: documentTypeCode,
        entity_kind: entityKind,
        prematch_entity_id: prematchEntityId || null,
        prematch_label: prematchLabel || null,
        fields: fieldValues,
      }),
    onSuccess: (data) => {
      setNotice('Reklassifizierung übernommen.')
      if (typeof onApplied === 'function') onApplied(data)
      onClose()
    },
    onError: (err) => setNotice(`Übernehmen Fehler: ${readableError(err)}`),
  })

  const FormComponent = useMemo(
    () => resolveReclassifyFormComponent(documentTypeCode),
    [documentTypeCode],
  )

  if (!open) return null

  return (
    <div className="fixed inset-0 z-[70] flex items-center justify-center bg-black/70 p-4" onClick={onClose}>
      <section
        className="askb-card max-h-[92vh] w-full max-w-4xl overflow-auto p-5"
        onClick={(event) => event.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-3 border-b border-border-glow pb-3">
          <div>
            <p className="text-xs uppercase tracking-[0.24em] text-text-muted">{title}</p>
            <p className="mt-1 text-sm text-text-primary">{subtitle || `${scope} · ${targetId}`}</p>
          </div>
          <button type="button" className="askb-input px-3 py-1 text-xs" onClick={onClose}>Schließen</button>
        </div>

        <div className="mt-4 space-y-4">
          <ReclassifyStepSelects
            documentTypeCode={documentTypeCode}
            entityKind={entityKind}
            prematchEntityId={prematchEntityId}
            prematchLabel={prematchLabel}
            onDocumentTypeChange={setDocumentTypeCode}
            onEntityKindChange={(value) => {
              setEntityKind(value)
              setPrematchEntityId('')
              setPrematchLabel('')
            }}
            onPrematchChange={(id, label) => {
              setPrematchEntityId(id)
              setPrematchLabel(label || '')
            }}
          />

          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              className="askb-button-primary px-4 py-2 text-xs uppercase tracking-[0.16em]"
              disabled={!documentTypeCode || previewMutation.isPending}
              onClick={() => previewMutation.mutate()}
            >
              {previewMutation.isPending ? 'Vorschau läuft…' : 'Vorschau laden'}
            </button>
            <button
              type="button"
              className="askb-input px-4 py-2 text-xs uppercase tracking-[0.16em]"
              disabled={!preview || applyMutation.isPending}
              onClick={() => applyMutation.mutate()}
            >
              {applyMutation.isPending ? 'Speichern…' : 'Übernehmen'}
            </button>
          </div>

          {preview?.steps && (
            <div className="rounded border border-border-glow/40 bg-bg-base/20 p-3 text-xs text-text-muted">
              <p>Text: {preview.steps.read_source || '—'} {preview.steps.cache_hit ? '(Cache)' : ''}</p>
              <p>Matching: {preview.steps.matching_status || '—'} · {preview.steps.prematch_label || '—'}</p>
            </div>
          )}

          {(preview?.steps?.field_schema?.length > 0 || Object.keys(fieldValues).length > 0) && (
            <FormComponent
              fieldSchema={preview?.steps?.field_schema || []}
              values={fieldValues}
              onChange={(key, value) => setFieldValues((prev) => ({ ...prev, [key]: value }))}
            />
          )}

          {notice && <p className="text-xs text-text-muted">{notice}</p>}
        </div>
      </section>
    </div>
  )
}
