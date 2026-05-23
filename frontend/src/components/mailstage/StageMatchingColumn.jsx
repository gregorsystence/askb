import { MatchTrafficLight } from './MatchTrafficLight'
import {
  mailClassificationLabel,
  resolveMailClassificationCodeForRow,
} from '../../features/mailbox/mailboxAttachmentApi'

const MAIL_MATCH_KEYS = ['entity_kind', 'prematch_entity_id', 'prematch_contact_id', 'mail_classification']

const FIELD_LABELS = {
  entity_kind: 'Entität',
  prematch_entity_id: 'Prematch Entität',
  prematch_contact_id: 'Prematch Kontakt',
  mail_classification: 'Klassifizierung Mail',
}

const EMAIL_STORAGE = 'documents_email'

function resolveMailClassificationCode(row, documentTypes = []) {
  return resolveMailClassificationCodeForRow(row, documentTypes)
}

function isMailClassificationValid(code, mailClassificationOptions = []) {
  const normalized = String(code || '').trim()
  if (!normalized) return false
  return mailClassificationOptions.some((opt) => String(opt.value) === normalized)
}

/** Client fallback when API preview is missing (e.g. live-log row before hydration). */
export function deriveMailMatchingFieldStatus(row, mailClassificationOptions = [], documentTypes = []) {
  const preview = row?.mail_matching_preview || {}
  if (preview.field_status && Object.keys(preview.field_status).length > 0) {
    return preview.field_status
  }

  const entityKind = String(row?.entity_kind || '').trim()
  const prematchEntityId = String(row?.prematch_entity_id || '').trim()
  const reasons = row?.matching_reasons || {}
  let contactId = String(
    preview.prematch_contact_id
    || reasons.prematch_contact_id
    || reasons.mandant_contact_id
    || '',
  ).trim()
  if (!contactId && entityKind === 'subunternehmer' && prematchEntityId) {
    contactId = prematchEntityId
  }

  const mailClass = resolveMailClassificationCode(row, documentTypes)
  const mailClassOk = isMailClassificationValid(mailClass, mailClassificationOptions)

  return {
    entity_kind: entityKind && entityKind !== 'unknown' ? 'match' : 'no_match',
    prematch_entity_id: prematchEntityId ? 'match' : 'no_match',
    prematch_contact_id: contactId ? 'match' : 'pending',
    mail_classification: mailClass
      ? (mailClassOk ? 'match' : 'no_match')
      : 'pending',
  }
}

function MatchingFieldRow({ label, children, status }) {
  return (
    <div className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-2 border-b border-border-glow/20 py-1.5 last:border-b-0">
      <div className="min-w-0">
        <p className="text-[10px] uppercase tracking-[0.12em] text-text-muted">{label}</p>
        <div className="mt-0.5 min-w-0">{children}</div>
      </div>
      <MatchTrafficLight status={status} />
    </div>
  )
}

/** Collapsed Stage-1 matching column: 4 select rows + ampel. */
export function StageMatchingColumn({
  row,
  entityOptions,
  prematchEntityOptions,
  contactOptions,
  mailClassificationOptions,
  documentTypes = [],
  tableSelectClass,
  onPatch,
}) {
  const preview = row?.mail_matching_preview || {}
  const fieldStatus = deriveMailMatchingFieldStatus(row, mailClassificationOptions, documentTypes)

  const entityKind = String(row?.entity_kind || 'unknown')
  const prematchEntityId = String(row?.prematch_entity_id || '')
  const explicitContactId = String(
    preview.prematch_contact_id
    || row?.matching_reasons?.prematch_contact_id
    || row?.matching_reasons?.mandant_contact_id
    || '',
  )
  const inheritedContact = entityKind === 'subunternehmer'
    && prematchEntityId
    && !explicitContactId
  const contactId = explicitContactId || (inheritedContact ? prematchEntityId : '')
  const mailClass = resolveMailClassificationCode(row, documentTypes)
  const docClassLabel = String(row?.classification_label_de || '').trim()
  const hasAttachments = Boolean(
    row?.has_attachments || Number(row?.attachment_count || 0) > 0,
  )

  return (
    <div className="min-w-[280px] rounded border border-border-glow/40 bg-bg-base/15 p-2.5" onClick={(e) => e.stopPropagation()}>
      <p className="text-[10px] uppercase tracking-[0.18em] text-text-primary">Matching</p>
      <div className="mt-1">
        <MatchingFieldRow label={FIELD_LABELS.entity_kind} status={fieldStatus.entity_kind}>
          <select
            className={tableSelectClass}
            value={entityKind}
            onChange={(e) => onPatch(row.id, {
              entity_kind: e.target.value,
              prematch_entity_id: null,
              prematch_label: null,
            })}
          >
            {entityOptions.map((opt) => (
              <option key={opt.value} value={opt.value}>{opt.label}</option>
            ))}
          </select>
        </MatchingFieldRow>

        <MatchingFieldRow label={FIELD_LABELS.prematch_entity_id} status={fieldStatus.prematch_entity_id}>
          <select
            className={tableSelectClass}
            value={prematchEntityId}
            onChange={(e) => {
              const option = prematchEntityOptions.find((x) => String(x.id) === String(e.target.value))
              onPatch(row.id, {
                prematch_entity_id: e.target.value || null,
                prematch_label: option?.label || null,
              })
            }}
          >
            <option value="">— kein Prematch —</option>
            {prematchEntityOptions.map((opt) => (
              <option key={opt.id} value={opt.id}>{opt.label}</option>
            ))}
          </select>
        </MatchingFieldRow>

        <MatchingFieldRow label={FIELD_LABELS.prematch_contact_id} status={fieldStatus.prematch_contact_id}>
          <select
            className={tableSelectClass}
            value={contactId}
            onChange={(e) => {
              const option = contactOptions.find((x) => String(x.id) === String(e.target.value))
              const inherited = entityKind === 'subunternehmer'
                && prematchEntityId
                && String(e.target.value) === prematchEntityId
              onPatch(row.id, {
                matching_reasons: {
                  ...(row.matching_reasons || {}),
                  prematch_contact_id: e.target.value || null,
                  prematch_contact_label: option?.label || null,
                  prematch_contact_inherited_from_entity: inherited,
                },
              })
            }}
          >
            <option value="">— optional —</option>
            {contactOptions.map((opt) => (
              <option key={opt.id} value={opt.id}>{opt.label}</option>
            ))}
          </select>
        </MatchingFieldRow>

        <MatchingFieldRow label={FIELD_LABELS.mail_classification} status={fieldStatus.mail_classification}>
          <select
            className={tableSelectClass}
            value={mailClass}
            onChange={(e) => onPatch(row.id, {
              matching_reasons: {
                ...(row.matching_reasons || {}),
                mail_classification: e.target.value || null,
                mail_classification_label: mailClassificationLabel(documentTypes, e.target.value),
              },
            })}
          >
            <option value="">— Mail-Typ —</option>
            {mailClassificationOptions.map((opt) => (
              <option key={opt.value} value={opt.value}>{opt.label}</option>
            ))}
          </select>
        </MatchingFieldRow>
        {hasAttachments && docClassLabel ? (
          <p className="mt-1 text-[10px] text-text-muted">
            Dokument: <span className="text-text-primary">{docClassLabel}</span>
          </p>
        ) : null}
      </div>
    </div>
  )
}

export { MAIL_MATCH_KEYS, FIELD_LABELS }
