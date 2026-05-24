import { TruncatedMessageId } from './TruncatedMessageId'
import { InvoicePreviewBlock } from './InvoicePreviewBlock'
import { MailBodyView } from '../../tools/email/MailBodyView'
import { MailMatchingFieldList } from '../../components/mailstage/MailMatchingFieldList'

const MATCHING_HIERARCHY_STEPS = [
  { key: 'mail', label: 'Mail' },
  { key: 'entity', label: 'Entität' },
  { key: 'prematch', label: 'Prematch' },
  { key: 'classification', label: 'Klassifizierung' },
]

function truncateJson(value, max = 240) {
  const text = JSON.stringify(value || {})
  if (text.length <= max) return text
  return `${text.slice(0, max)}…`
}

export function StageItemDetailPanel({ row, hierarchyStep, research, classificationBundle }) {
  const emailFirst = row?.matching_reasons?.email_first_cache || {}
  const sender = emailFirst?.sender || {}
  const docTerms = emailFirst?.doc_type_terms || {}
  const recipientHints = Array.isArray(emailFirst?.recipient_hints) ? emailFirst.recipient_hints : []
  const recipientAddresses = Array.isArray(emailFirst?.recipient_addresses)
    ? emailFirst.recipient_addresses
    : Array.isArray(row?.matching_reasons?.recipient_addresses)
      ? row.matching_reasons.recipient_addresses
      : recipientHints
  const counterpartyEmails = Array.isArray(row?.matching_reasons?.counterparty_emails)
    ? row.matching_reasons.counterparty_emails
    : []
  const mailDirection = row?.direction || row?.matching_reasons?.mail_direction || ''
  const identityCandidates = Array.isArray(row?.matching_reasons?.identity_candidates)
    ? row.matching_reasons.identity_candidates
    : []
  const sentWithoutRecipients = mailDirection === 'sent' && recipientAddresses.length === 0

  return (
    <div className="space-y-3">
      <div className="grid grid-cols-1 gap-3 lg:grid-cols-3">
        <div className="rounded border border-border-glow/40 bg-bg-base/30 p-2">
          <p className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Mailinhalt</p>
          <p className="mt-2 text-text-muted">Betreff</p>
          <p className="text-text-primary break-words">{row.subject || '—'}</p>
          <p className="mt-2 text-text-muted">Mailtext</p>
          <MailBodyView
            body_html={row.body_html}
            body_text={row.body_text}
            body_preview={row.body_preview}
            signature_text={row.signature_text}
            className="mt-1"
            plainClassName="mt-1 max-h-[576px] overflow-auto text-xs"
            iframeMinHeight={420}
            iframeMaxHeight={576}
          />
          <div className="mt-3 rounded border border-border-glow/30 bg-bg-base/20 p-2">
            <p className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Matching-Hierarchie</p>
            <div className="mt-2 flex flex-wrap items-center gap-2">
              {MATCHING_HIERARCHY_STEPS.map((step, index) => {
                const stepNumber = index + 1
                const active = hierarchyStep === stepNumber
                const done = hierarchyStep > stepNumber
                return (
                  <div key={step.key} className="flex items-center gap-2">
                    <span
                      className={`rounded px-2 py-1 text-[10px] uppercase tracking-[0.14em] ${
                        active
                          ? 'border border-accent bg-accent/20 text-text-primary'
                          : done
                            ? 'border border-success/50 bg-success/10 text-success'
                            : 'border border-border-glow/40 text-text-muted'
                      }`}
                    >
                      {step.label}
                    </span>
                    {index < MATCHING_HIERARCHY_STEPS.length - 1 && (
                      <span className="text-text-faint">→</span>
                    )}
                  </div>
                )
              })}
            </div>
          </div>
        </div>

        <div className="space-y-2">
          <div className="rounded border border-border-glow/40 bg-bg-base/30 p-2">
            <p className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Schritt: Mail</p>
            <p className="mt-1 text-text-primary">
              Sender: {sender.email || row.sender_email || '—'}{' '}
              {sender.name || row.sender_name ? `(${sender.name || row.sender_name})` : ''}
            </p>
            <p className="text-text-primary">
              Recipient Hints: {recipientHints.join(', ') || '—'}
            </p>
            <p className="text-text-primary">
              Empfänger (To/Cc): {recipientAddresses.join(', ') || '—'}
            </p>
            {sentWithoutRecipients && (
              <p className="mt-1 text-warning">
                Graph-Empfänger fehlt — Rescan empfohlen, damit Postausgang-Matching die To/Cc-Adressen erhält.
              </p>
            )}
            {!!counterpartyEmails.length && (
              <p className="text-text-muted">
                Counterparty-Match:{' '}
                <span className="text-text-primary">{counterpartyEmails.join(', ')}</span>
              </p>
            )}
            {!!mailDirection && (
              <p className="text-text-muted">
                Richtung: <span className="text-text-primary">{mailDirection === 'sent' ? 'Postausgang' : 'Posteingang'}</span>
              </p>
            )}
          </div>
          <div className="rounded border border-accent-soft/30 bg-bg-base/30 p-2">
            <p className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Schritt: Entität / Prematch</p>
            <p className="mt-1 text-text-muted">
              Prematch Reason: <span className="text-text-primary">{row.prematch_reason || '—'}</span>
            </p>
            <p className="text-text-muted">
              Prematch Confidence: <span className="text-text-primary">{row.prematch_confidence ?? '—'}</span>
            </p>
            {!!identityCandidates.length && (
              <p className="text-text-muted">
                Kandidaten:{' '}
                <span className="text-text-primary">
                  {identityCandidates.map((c) => `${c.kind}:${c.entity_id} (${Math.round(Number(c.score || 0) * 100)}%)`).join(', ')}
                </span>
              </p>
            )}
          </div>
          <div className="rounded border border-accent-soft/40 bg-bg-base/30 p-2">
            <p className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Schritt: Klassifizierung</p>
            <p className="mt-1 text-text-primary">
              Doc-Type Terms: {docTerms.code || '—'} ({(docTerms.hits || []).join(', ') || 'no-hits'})
            </p>
          </div>

          {classificationBundle?.mail_matching_preview ? (
            <MailMatchingFieldList preview={classificationBundle.mail_matching_preview} scope="mail" />
          ) : null}

          {research && (
            <>
              <div className="rounded border border-accent-soft/40 bg-bg-base/20 p-2">
                <p className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Querresearch beste Treffer</p>
                <p className="mt-1 text-text-primary">Subunternehmer: {(research.best?.subunternehmer || []).map((h) => h.label).join(' | ') || '—'}</p>
                <p className="text-text-primary">Kunden: {(research.best?.kunde || []).map((h) => h.label).join(' | ') || '—'}</p>
                <p className="text-text-primary">Kontakte: {(research.best?.kundenkontakt || []).map((h) => h.label).join(' | ') || '—'}</p>
                <p className="text-text-primary">Mandant: {(research.best?.mandant || []).map((h) => h.label).join(' | ') || '—'}</p>
                <p className="text-text-primary">Mandantenkontakt: {(research.best?.mandantkontakt || []).map((h) => h.label).join(' | ') || '—'}</p>
                <p className="text-text-primary">Lieferanten: {(research.best?.lieferant || []).map((h) => h.label).join(' | ') || '—'}</p>
              </div>
              <div className="rounded border border-accent-soft/40 bg-bg-base/20 p-2">
                <p className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Datei-Hash Bestand</p>
                {(research.best?.documents_by_hash || []).map((docHit) => (
                  <p key={docHit.attachment_id} className="text-text-primary">
                    {docHit.attachment_name}: {docHit.existing_document_id} ({docHit.reason})
                  </p>
                ))}
                {!research.best?.documents_by_hash?.length && (
                  <p className="text-text-muted">Keine vorhandenen Dokumente per Hash gefunden.</p>
                )}
                {!!research.alternatives?.documents_by_hash?.length && (
                  <div className="mt-1">
                    <p className="text-[10px] text-text-muted">
                      Ohne Treffer ({research.alternatives.documents_by_hash.length})
                    </p>
                    {research.alternatives.documents_by_hash.slice(0, 5).map((docHit) => (
                      <p key={`alt-${docHit.attachment_id}`} className="text-text-muted">
                        {docHit.attachment_name}: {docHit.reason}
                      </p>
                    ))}
                  </div>
                )}
              </div>
            </>
          )}
        </div>

        <div className="rounded border border-border-glow/40 bg-bg-base/30 p-2">
          <p className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Messagedaten</p>
          <div className="mt-2 space-y-2 text-xs">
            <p className="text-text-muted">
              Message ID: <TruncatedMessageId value={row.message_id} />
            </p>
            <p className="text-text-muted">
              Internet Message ID:{' '}
              <span className="break-all text-text-primary">{row.internet_message_id || '—'}</span>
            </p>
            <p className="text-text-muted">
              Run ID: <span className="break-all text-text-primary">{row.run_id || '—'}</span>
            </p>
            <p className="text-text-muted">
              Ordnerpfad: <span className="break-all text-text-primary">{row.source_folder_path || '—'}</span>
            </p>
            {!!mailDirection && (
              <p className="text-text-muted">
                Richtung: <span className="text-text-primary">{mailDirection === 'sent' ? 'Postausgang' : 'Posteingang'}</span>
              </p>
            )}
            <p className="text-text-muted">
              Matching Reasons:{' '}
              <span className="text-text-primary break-all">{truncateJson(row.matching_reasons || {})}</span>
            </p>
            <p className="text-text-muted">
              Committed at: <span className="text-text-primary">{row.committed_at || '—'}</span>
            </p>
          </div>
          <InvoicePreviewBlock
            bundle={classificationBundle}
            classificationType={row.classification_type}
          />
        </div>
      </div>

      {!!row.stage_timeline?.length && (
        <div className="rounded border border-border-glow/40 bg-bg-base/20 p-2">
          <p className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Pipeline Status</p>
          <div className="mt-1 grid gap-1 md:grid-cols-2">
            {row.stage_timeline.map((step) => (
              <p key={`${row.id}-${step.stage}`} className="text-text-primary">
                {step.stage}: {step.status} ({step.detail})
              </p>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}
