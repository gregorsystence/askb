import { MatchTrafficLight } from './MatchTrafficLight'

const FIELD_LABELS = {
  entity_kind: 'Entität',
  prematch_contact_type: 'Kontakttyp',
  prematch_contact_id: 'Kontakt',
  mail_classification: 'Mail-Klassifizierung',
  document_classification: 'Dokument-Klassifizierung',
}

/** Collapsed matching row with per-field traffic lights (mail or attachment scope). */
export function MailMatchingFieldList({ preview, scope = 'mail' }) {
  if (!preview || typeof preview !== 'object') return null
  const fieldStatus = preview.field_status || {}
  const keys =
    scope === 'attachment'
      ? ['entity_kind', 'prematch_contact_type', 'prematch_contact_id', 'document_classification']
      : ['entity_kind', 'prematch_contact_type', 'prematch_contact_id', 'mail_classification']

  const values = {
    entity_kind: preview.entity_kind,
    prematch_contact_type: preview.prematch_contact_type,
    prematch_contact_id: preview.prematch_contact_label || preview.prematch_contact_id,
    mail_classification: preview.mail_classification,
    document_classification: preview.document_classification,
  }

  return (
    <div className="rounded border border-border-glow/40 bg-bg-base/20 p-3">
      <p className="text-[10px] uppercase tracking-[0.16em] text-text-muted">
        Matching ({scope === 'attachment' ? 'Anhang' : 'Mail'})
      </p>
      <ul className="mt-2 space-y-2">
        {keys.map((key) => (
          <li key={key} className="flex items-center justify-between gap-3 text-sm">
            <span className="text-text-muted">{FIELD_LABELS[key] || key}</span>
            <span className="flex items-center gap-2">
              <span className="max-w-[12rem] truncate text-text-primary">{values[key] || '—'}</span>
              <MatchTrafficLight status={fieldStatus[key]} />
            </span>
          </li>
        ))}
      </ul>
      {preview.contact_create_suggested ? (
        <p className="mt-2 text-xs text-amber-300">Kontakt anlegen vorgeschlagen</p>
      ) : null}
      {Array.isArray(preview.enrichment_forms) && preview.enrichment_forms.length > 0 ? (
        <div className="mt-2 space-y-1">
          <p className="text-[10px] uppercase tracking-[0.14em] text-text-muted">Daten prüfen / anlegen</p>
          {preview.enrichment_forms.map((form, idx) => (
            <p key={`${form.form_code}-${idx}`} className="text-xs text-amber-200">
              Formular: {form.form_code}
              {form.status ? ` (${form.status})` : ''}
            </p>
          ))}
        </div>
      ) : null}
      {preview.matchtype ? (
        <p className="mt-1 text-[10px] text-text-faint">Matchtyp: {preview.matchtype}</p>
      ) : null}
      {preview.matching_not_relevant ? (
        <p className="mt-1 text-xs text-text-muted">Matching nicht relevant (Newsletter/Werbung)</p>
      ) : null}
    </div>
  )
}
