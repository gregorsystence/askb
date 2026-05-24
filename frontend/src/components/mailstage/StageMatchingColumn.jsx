import { MatchTrafficLight } from './MatchTrafficLight'
import { MailIdentityEnrichmentPanel } from './MailIdentityEnrichmentPanel'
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

/** Resolve contact id shown in the Prematch-Kontakt select. */
export function resolveMailMatchingContactId(row, contactOptions = []) {
  const preview = row?.mail_matching_preview || {}
  const reasons = row?.matching_reasons || {}
  const entityKind = String(row?.entity_kind || '').trim()
  const prematchEntityId = String(row?.prematch_entity_id || '').trim()
  let contactId = String(
    preview.prematch_contact_id
    || reasons.prematch_contact_id
    || reasons.mandant_contact_id
    || '',
  ).trim()
  const inheritedFromEntity = Boolean(
    preview.prematch_contact_inherited_from_entity
    || reasons.prematch_contact_inherited_from_entity,
  )
  if (!contactId && prematchEntityId) {
    const entityDerived = contactOptions.find((opt) => String(opt.id) === prematchEntityId)
    if (entityDerived || inheritedFromEntity || entityKind === 'subunternehmer') {
      contactId = prematchEntityId
    }
  }
  if (!contactId && entityKind === 'subunternehmer' && prematchEntityId) {
    contactId = prematchEntityId
  }
  return contactId
}

function isCompletePreviewFieldStatus(fieldStatus) {
  if (!fieldStatus || typeof fieldStatus !== 'object') return false
  return MAIL_MATCH_KEYS.every((key) => fieldStatus[key] === 'match')
}

/** Derive traffic-light status from current row values (not stale live-log preview). */
export function deriveMailMatchingFieldStatus(
  row,
  mailClassificationOptions = [],
  documentTypes = [],
  { contactOptions = [] } = {},
) {
  const preview = row?.mail_matching_preview || {}
  const reasons = row?.matching_reasons || {}
  const entityKind = String(row?.entity_kind || '').trim()
  const prematchEntityId = String(row?.prematch_entity_id || '').trim()
  const matchingStatus = String(row?.matching_status || '').trim()

  if (
    matchingStatus === 'matched'
    && isCompletePreviewFieldStatus(preview.field_status)
    && !reasons.identity_conflict
    && !preview.identity_conflict
  ) {
    return { ...preview.field_status }
  }

  const contactId = resolveMailMatchingContactId(row, contactOptions)
  const contactInherited = Boolean(
    reasons.prematch_contact_inherited_from_entity
    || preview.prematch_contact_inherited_from_entity,
  )

  const mailClass = resolveMailClassificationCode(row, documentTypes)
  const mailClassOk = isMailClassificationValid(mailClass, mailClassificationOptions)

  const entityOk = Boolean(entityKind && entityKind !== 'unknown')
  const prematchOk = Boolean(prematchEntityId)
  const contactOk = Boolean(contactId)

  if (matchingStatus === 'matched' && entityOk && prematchOk && mailClass && mailClassOk) {
    return {
      entity_kind: 'match',
      prematch_entity_id: 'match',
      prematch_contact_id: 'match',
      mail_classification: 'match',
    }
  }

  const allSelectsFilled = entityOk && prematchOk && contactOk && Boolean(mailClass) && mailClassOk

  if (allSelectsFilled) {
    return {
      entity_kind: 'match',
      prematch_entity_id: 'match',
      prematch_contact_id: 'match',
      mail_classification: 'match',
    }
  }

  const firmExactEmail = (
    String(reasons.identity_source || preview.identity_source || '') === 'exact_email'
    && ['kunde', 'lieferant', 'mandant', 'subunternehmer'].includes(entityKind)
  )
  const entityResolved = entityOk && prematchOk && (matchingStatus === 'matched' || firmExactEmail)

  let contactStatus = 'pending'
  if (contactOk || contactInherited || (firmExactEmail && !reasons.contact_create_suggested)) {
    contactStatus = 'match'
  } else if (reasons.contact_create_suggested && !contactOk) {
    contactStatus = 'no_match'
  }

  const staleConflict = Boolean(reasons.identity_conflict || preview.identity_conflict)
  const entityStatus = entityOk && prematchOk && (!staleConflict || entityResolved) ? 'match' : (entityOk ? 'pending' : 'no_match')
  const prematchStatus = prematchOk && (!staleConflict || entityResolved) ? 'match' : (prematchOk ? 'pending' : 'no_match')

  return {
    entity_kind: entityStatus,
    prematch_entity_id: prematchStatus,
    prematch_contact_id: contactStatus,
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
  const explicitContactId = resolveMailMatchingContactId(row, contactOptions)
  let contactId = explicitContactId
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
        <MailIdentityEnrichmentPanel
          row={row}
          onPatchRow={(rowId, patch) => onPatch(rowId, patch)}
        />
      </div>
    </div>
  )
}

export { MAIL_MATCH_KEYS, FIELD_LABELS }
