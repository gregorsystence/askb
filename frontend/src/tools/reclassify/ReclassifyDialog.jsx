import { useEffect, useMemo, useState } from 'react'
import { useMutation } from '@tanstack/react-query'
import { DocumentFormRenderer } from '../../features/document-forms/DocumentFormRenderer'
import { resolveDocumentFormModule } from '../../features/document-forms/registry'
import { useDocumentFormPrefill } from '../../features/document-forms/useDocumentFormPrefill'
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
  const [fieldMeta, setFieldMeta] = useState({})
  const [preview, setPreview] = useState(null)
  const [notice, setNotice] = useState('')

  useEffect(() => {
    if (!open) return
    setDocumentTypeCode(initialDocumentTypeCode || '')
    setEntityKind(initialEntityKind || 'unknown')
    setPrematchEntityId(initialPrematchEntityId || '')
    setPrematchLabel(initialPrematchLabel || '')
    setFieldValues({})
    setFieldMeta({})
    setPreview(null)
    setNotice('')
  }, [open, targetId, initialDocumentTypeCode, initialEntityKind, initialPrematchEntityId, initialPrematchLabel])

  const formModule = useMemo(() => resolveDocumentFormModule(documentTypeCode), [documentTypeCode])

  const prefillQuery = useDocumentFormPrefill({
    scope,
    targetId,
    documentTypeCode,
    entityKind,
    prematchEntityId,
    prematchLabel,
    fields: fieldValues,
    enabled: open && Boolean(documentTypeCode && targetId),
    onSuccess: (data) => {
      setPreview(data)
      setFieldValues(data?.steps?.accepted_fields || {})
      const meta = {}
      for (const key of Object.keys(data?.steps?.accepted_fields || {})) {
        meta[key] = { source: 'engine', confidence: 1, validation_state: 'filled' }
      }
      setFieldMeta(meta)
      setNotice(data?.steps?.cache_hit ? 'Vorschau aus Cache/DB geladen.' : 'Auto-Klassifizierung abgeschlossen.')
    },
  })

  useEffect(() => {
    if (prefillQuery.isError) {
      setNotice(`Vorschau Fehler: ${readableError(prefillQuery.error)}`)
    }
  }, [prefillQuery.isError, prefillQuery.error])

  const applyMutation = useMutation({
    mutationFn: () =>
      reclassifyApi.apply({
        scope,
        target_id: targetId,
        document_type_code: documentTypeCode,
        entity_kind: entityKind,
        prematch_entity_id: String(prematchEntityId || '').trim() || null,
        prematch_label: String(prematchLabel || '').trim() || null,
        fields: fieldValues,
      }),
    onSuccess: (data) => {
      setNotice('Reklassifizierung übernommen.')
      if (typeof onApplied === 'function') onApplied(data)
      onClose()
    },
    onError: (err) => setNotice(`Übernehmen Fehler: ${readableError(err)}`),
  })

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
              className="askb-input px-4 py-2 text-xs uppercase tracking-[0.16em]"
              disabled={!documentTypeCode || prefillQuery.isPending}
              onClick={() => prefillQuery.triggerPrefill(0)}
            >
              {prefillQuery.isPending ? 'Klassifizierung läuft…' : 'Erneut klassifizieren'}
            </button>
            <button
              type="button"
              className="askb-button-primary px-4 py-2 text-xs uppercase tracking-[0.16em]"
              disabled={!Object.keys(fieldValues).length || applyMutation.isPending}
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

          {(Object.keys(fieldValues).length > 0 || formModule.fieldOrder.length > 0) && (
            <DocumentFormRenderer
              module={formModule}
              values={fieldValues}
              fieldMeta={fieldMeta}
              currency={String(fieldValues.currency || 'EUR')}
              onChange={(key, value) => setFieldValues((prev) => ({ ...prev, [key]: value }))}
            />
          )}

          {notice && <p className="text-xs text-text-muted">{notice}</p>}
        </div>
      </section>
    </div>
  )
}
