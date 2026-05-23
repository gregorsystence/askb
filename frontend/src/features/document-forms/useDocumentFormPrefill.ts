import { useCallback, useEffect, useRef } from 'react'
import { useMutation } from '@tanstack/react-query'
import { reclassifyApi } from '../../tools/reclassify/reclassifyApi'

type PrefillArgs = {
  scope: string
  targetId: string
  documentTypeCode: string
  entityKind?: string
  prematchEntityId?: string
  prematchLabel?: string
  fields?: Record<string, unknown>
  enabled?: boolean
}

export function useDocumentFormPrefill({
  scope,
  targetId,
  documentTypeCode,
  entityKind,
  prematchEntityId,
  prematchLabel,
  fields,
  enabled = true,
  onSuccess,
}: PrefillArgs & { onSuccess?: (data: unknown) => void }) {
  const debounceRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const mutation = useMutation({
    mutationFn: () =>
      reclassifyApi.preview({
        scope,
        target_id: targetId,
        document_type_code: documentTypeCode,
        entity_kind: entityKind,
        prematch_entity_id: prematchEntityId || null,
        prematch_label: prematchLabel || null,
        fields: fields || {},
      }),
    onSuccess,
  })

  const trigger = useCallback(
    (delayMs = 300) => {
      if (!enabled || !targetId || !documentTypeCode) return
      if (debounceRef.current) clearTimeout(debounceRef.current)
      debounceRef.current = setTimeout(() => mutation.mutate(), delayMs)
    },
    [enabled, targetId, documentTypeCode, entityKind, prematchEntityId, prematchLabel, fields, mutation],
  )

  useEffect(() => () => {
    if (debounceRef.current) clearTimeout(debounceRef.current)
  }, [])

  useEffect(() => {
    trigger(300)
  }, [scope, targetId, documentTypeCode, entityKind, prematchEntityId, prematchLabel, enabled])

  return { ...mutation, triggerPrefill: trigger }
}
