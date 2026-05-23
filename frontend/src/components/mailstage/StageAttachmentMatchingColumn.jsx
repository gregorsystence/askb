import { MatchTrafficLight } from './MatchTrafficLight'

const ATTACHMENT_MATCH_KEYS = ['entity_kind', 'prematch_entity_id', 'prematch_contact_id', 'document_classification']

const FIELD_LABELS = {
  entity_kind: 'Entität',
  prematch_entity_id: 'Prematch Entität',
  prematch_contact_id: 'Prematch Kontakt',
  document_classification: 'Dokumententyp',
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

export function deriveAttachmentMatchingFieldStatus(preview, row, docClassificationOptions = []) {
  if (preview?.field_status && Object.keys(preview.field_status).length > 0) {
    return preview.field_status
  }
  const entityKind = String(preview?.entity_kind || row?.entity_kind || '').trim()
  const prematchEntityId = String(preview?.prematch_entity_id || row?.prematch_entity_id || '').trim()
  const reasons = row?.matching_reasons || {}
  let contactId = String(
    preview?.prematch_contact_id
    || reasons.prematch_contact_id
    || reasons.mandant_contact_id
    || '',
  ).trim()
  if (!contactId && entityKind === 'subunternehmer' && prematchEntityId) {
    contactId = prematchEntityId
  }
  const docClass = String(
    preview?.document_classification
    || preview?.extracted_classification
    || '',
  ).trim()
  const docOk = docClass && docClass !== 'other'
    && docClassificationOptions.some((opt) => String(opt.value) === docClass)

  return {
    entity_kind: entityKind && entityKind !== 'unknown' ? 'match' : 'no_match',
    prematch_entity_id: prematchEntityId ? 'match' : 'no_match',
    prematch_contact_id: contactId ? 'match' : 'pending',
    document_classification: docClass ? (docOk ? 'match' : 'no_match') : 'pending',
  }
}

/** Per-attachment matching: 4 select rows + ampel (Anhang-Block Spalte 2). */
export function StageAttachmentMatchingColumn({
  row,
  attachment,
  preview,
  entityOptions,
  prematchEntityOptions,
  contactOptions,
  docClassificationOptions,
  docClassificationValue,
  tableSelectClass,
  onPatchMail,
  onPatchAttachment,
}) {
  const fieldStatus = deriveAttachmentMatchingFieldStatus(preview, row, docClassificationOptions)
  const entityKind = String(row?.entity_kind || 'unknown')
  const prematchEntityId = String(row?.prematch_entity_id || '')
  const explicitContactId = String(
    preview?.prematch_contact_id
    || row?.matching_reasons?.prematch_contact_id
    || row?.matching_reasons?.mandant_contact_id
    || '',
  )
  const inheritedContact = entityKind === 'subunternehmer' && prematchEntityId && !explicitContactId
  const contactId = explicitContactId || (inheritedContact ? prematchEntityId : '')

  return (
    <div className="min-w-[260px] rounded border border-border-glow/40 bg-bg-base/15 p-2.5" onClick={(e) => e.stopPropagation()}>
      <p className="text-[10px] uppercase tracking-[0.18em] text-text-primary">Dokument-Matching</p>
      <div className="mt-1">
        <MatchingFieldRow label={FIELD_LABELS.entity_kind} status={fieldStatus.entity_kind}>
          <select
            className={tableSelectClass}
            value={entityKind}
            onChange={(e) => onPatchMail(row.id, {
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
              onPatchMail(row.id, {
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
              onPatchMail(row.id, {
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

        <MatchingFieldRow label={FIELD_LABELS.document_classification} status={fieldStatus.document_classification}>
          <select
            className={tableSelectClass}
            value={docClassificationValue}
            onChange={(e) => onPatchAttachment(attachment.id, {
              extracted_classification: e.target.value,
            })}
          >
            {docClassificationOptions.map((opt) => (
              <option key={opt.value} value={opt.value}>{opt.label}</option>
            ))}
          </select>
        </MatchingFieldRow>
      </div>
    </div>
  )
}

export { ATTACHMENT_MATCH_KEYS, FIELD_LABELS as ATTACHMENT_FIELD_LABELS }
