import { useMemo } from 'react'
import { useQuery } from '@tanstack/react-query'
import { emailStageApi } from '../../lib/api'
import {
  actionLabelWhileClassifying,
  classificationActionsForRow,
} from './adding_while_classification'

/**
 * Inline classification workspace for one Stage-1 item.
 *
 * Sources its data from `/mail-stage/items/{id}/classification-bundle`
 * (see backend ClassificationBundleDTO). Document preview lives under
 * "Dokument ansehen" in the attachment panel — not duplicated here.
 */
export function ClassificationWorkspace({
  itemId,
  classificationType,
  row,
  attachmentId = null,
  onApplyAction,
  onOpenCreateForm,
  research,
}) {
  const bundleQuery = useQuery({
    queryKey: ['email-stage-classification-bundle', itemId],
    queryFn: () => emailStageApi.getClassificationBundle(itemId),
    enabled: Boolean(itemId),
    staleTime: 4000,
  })

  const bundle = bundleQuery.data
  const email = bundle?.email
  const documents = useMemo(() => {
    const all = bundle?.documents || []
    if (!attachmentId) return all
    return all.filter((doc) => String(doc.attachment_id) === String(attachmentId))
  }, [attachmentId, bundle?.documents])
  const certificates = useMemo(() => {
    const all = bundle?.certificates || []
    if (!attachmentId) return all
    return all.filter((cert) => String(cert.attachment_id) === String(attachmentId))
  }, [attachmentId, bundle?.certificates])
  const effectiveClassificationType = useMemo(() => {
    if (documents.length === 1 && documents[0]?.doc_type_code) {
      return documents[0].doc_type_code
    }
    return classificationType
  }, [classificationType, documents])

  const actions = useMemo(
    () => classificationActionsForRow(effectiveClassificationType, row),
    [effectiveClassificationType, row],
  )

  function handleActionClick(action) {
    if (action.startsWith('create_') && typeof onOpenCreateForm === 'function') {
      onOpenCreateForm(action, research?.takeover_suggestion || {}, research)
      return
    }
    if (typeof onApplyAction !== 'function') return
    onApplyAction({
      action_type: action,
      payload: {
        entity_id: row?.prematch_entity_id,
        entity_kind: row?.entity_kind,
        label: row?.prematch_label,
        contractor_name: row?.sender_name || 'Unbekannt',
        contractor_id: row?.prematch_entity_id,
        company_name: row?.sender_name || 'Neue Firma',
        name: row?.sender_name || 'Neuer Lieferant',
        email: row?.sender_email,
        last_name: row?.sender_name || 'Kontakt',
        customer_id: row?.prematch_entity_id,
      },
    })
  }

  if (bundleQuery.isLoading) {
    return (
      <div className="mt-3 rounded border border-border-glow/30 bg-bg-base/10 p-2">
        <p className="text-[10px] uppercase tracking-[0.16em] text-text-muted">
          Classification Workspace
        </p>
        <p className="text-text-muted text-xs">Lade Klassifizierungsdaten...</p>
      </div>
    )
  }

  if (bundleQuery.isError || !bundle) {
    return (
      <div className="mt-3 rounded border border-border-glow/30 bg-bg-base/10 p-2">
        <p className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Übernahmeaktionen</p>
        <div className="mt-2 flex flex-wrap gap-2">
          {actions.map((action) => (
            <button
              key={action}
              type="button"
              className="rounded border border-border-glow/60 px-2 py-1 text-[10px] uppercase tracking-[0.16em] text-text-primary hover:bg-bg-base/40"
              onClick={() => handleActionClick(action)}
            >
              {actionLabelWhileClassifying(action)}
            </button>
          ))}
        </div>
      </div>
    )
  }

  const looksLikeCertificate = certificates.length > 0
    || /certificate|nachweis|schein|pass|a1|insurance/i.test(String(effectiveClassificationType || ''))

  return (
    <div className="mt-3 rounded border border-border-glow/40 bg-bg-base/20 p-3">
      <div className="flex items-center justify-between">
        <p className="text-[10px] uppercase tracking-[0.16em] text-text-muted">
          Classification Workspace
        </p>
        <p className="text-[10px] text-text-muted">
          Doc-Type: {documents[0]?.doc_type_code || email?.classification_type || effectiveClassificationType || '—'}
        </p>
      </div>

      <div className="mt-3">
        <p className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Übernahmeaktionen</p>
        <div className="mt-2 flex flex-wrap gap-2">
          {actions.map((action) => (
            <button
              key={action}
              type="button"
              className="rounded border border-border-glow/60 px-2 py-1 text-[10px] uppercase tracking-[0.16em] text-text-primary hover:bg-bg-base/40"
              onClick={() => handleActionClick(action)}
            >
              {actionLabelWhileClassifying(action)}
            </button>
          ))}
        </div>
      </div>

      {documents.length > 0 && (
        <p className="mt-3 text-[11px] text-text-muted">
          {documents.length} Dokument(e) klassifiziert — Preview/Text über „Dokument ansehen“ je Anhang.
        </p>
      )}

      {looksLikeCertificate && (
        <div className="mt-3 rounded border border-accent/40 bg-accent/5 p-2 text-xs">
          <p className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Schein / Zertifikat</p>
          {certificates.length === 0 && (
            <p className="text-text-muted">Noch keine Zertifikats-Extraktion verfügbar.</p>
          )}
          {certificates.map((cert) => (
            <div key={cert.attachment_id} className="grid grid-cols-2 gap-x-3 gap-y-1">
              <p>Typ: <span className="text-text-primary">{cert.cert_type || '—'}</span></p>
              <p>Referenznr.: <span className="text-text-primary">{cert.cert_reference_no || '—'}</span></p>
              <p>Gültig ab: <span className="text-text-primary">{cert.valid_from || '—'}</span></p>
              <p>Gültig bis: <span className="text-text-primary">{cert.valid_until || '—'}</span></p>
              {cert.is_replacement_of_existing && (
                <p className="col-span-2 text-warning">
                  Ersetzt bestehendes Dokument {cert.replaced_document_id || ''}
                </p>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
