import { MatchTrafficLight } from '../mailstage/MatchTrafficLight'
import { formatCommitBlockers, formatReviewHints } from './PaymentMatchBars'
import { PaymentClassificationWorkspace } from '../../pages/payment_import/PaymentClassificationWorkspace'

const ENTITY_KIND_OPTIONS = [
  { value: 'subunternehmer', label: 'Subunternehmer' },
  { value: 'lieferant', label: 'Lieferant' },
  { value: 'kunde', label: 'Kunde' },
  { value: 'mandant', label: 'Mandant' },
  { value: 'finanzamt', label: 'Finanzamt' },
  { value: 'other_contact', label: 'Sonstiger Kontakt' },
]

const PAYMENT_MATCH_KEYS = ['entity_kind', 'entity_id', 'prematch_contact_id']

const FIELD_LABELS = {
  entity_kind: 'Entität',
  entity_id: 'Prematch Entität',
  prematch_contact_id: 'Prematch Kontakt',
  bb_posting_account: 'Buchungskonto',
}

const POSTING_SOURCE_LABELS = {
  rule_sub_invoice: 'Regel Sub+RG-NR',
  rule_sub_entity: 'Regel Sub+Rechnung',
  rule_subunternehmer: 'Regel Subunternehmer',
  rule_privatentnahme: 'Regel Privatentnahme',
  rule_privateinlage: 'Regel Privateinlage',
  rule_incoming_customer: 'Regel Eingang Kunde',
  rule_purpose_pattern: 'Regel Verwendungszweck',
  account_reference: 'Kontonummer-Referenz',
  invoice: 'Rechnung',
  manual: 'Manuell',
  suggested: 'Vorschlag',
}

const SOURCE_LABELS = {
  counterparty_iban: 'IBAN',
  buzzword_db: 'Buzzword',
  invoice_reference: 'Rechnung',
  manual: 'Manuell',
  customer_reference: 'Kundenreferenz',
  iban_amount_date: 'CSV IBAN+Datum+Betrag',
  amount_date_name: 'CSV Datum+Betrag+Name',
  amount_date_only: 'CSV Datum+Betrag',
  rule_microsoft_o365: 'Regel Microsoft',
  rule_mopla_dticket: 'Regel MoPla',
  rule_n26_bank_fee_lieferant: 'Regel N26 Gebühr',
  rule_n26_credit_mandant: 'Regel N26 Kredit',
  bank_entity_confirmed: 'Bank bestätigt',
  bank_entity_authoritative: 'Bank autoritativ',
  posting_bank_crosscheck: 'Bank+Konto',
}

const CSV_STATUS_LABELS = {
  matched: 'CSV↔BB verknüpft',
  committed: 'CSV committet',
  conflict: 'CSV-Konflikt',
  unmatched: 'CSV offen',
  missing: 'CSV fehlt',
  none: 'Kein CSV-Import',
}

function sourceLabel(source) {
  return SOURCE_LABELS[source] || source || '—'
}

function postingSourceLabel(source) {
  return POSTING_SOURCE_LABELS[source] || source || '—'
}

export function resolvePaymentContactId(row, contactOptions = []) {
  const preview = row?.payment_matching_preview || {}
  const entscheidung = row?.matching_reasons?.entscheidung || {}
  const flat = row?.matching_reasons || {}
  let contactId = String(
    preview.prematch_contact_id
    || entscheidung.prematch_contact_id
    || flat.prematch_contact_id
    || '',
  ).trim()
  const entityKind = String(row?.entity_kind || '').trim()
  const entityId = String(row?.entity_id || '').trim()
  const inherited = Boolean(
    preview.prematch_contact_inherited_from_entity
    || entscheidung.prematch_contact_inherited_from_entity
    || flat.prematch_contact_inherited_from_entity,
  )
  if (!contactId && entityId && (inherited || entityKind === 'subunternehmer')) {
    contactId = entityId
  }
  if (contactId && !contactOptions.some((opt) => String(opt.value) === contactId)) {
    return contactId
  }
  return contactId
}

function isCompleteFieldStatus(fieldStatus) {
  if (!fieldStatus || typeof fieldStatus !== 'object') return false
  return PAYMENT_MATCH_KEYS.every((key) => {
    const st = String(fieldStatus[key] || '').toLowerCase()
    return st === 'match' || st === 'none'
  })
}

export function resolvePaymentFieldStatus(row) {
  const preview = row?.payment_matching_preview || {}
  const matchingStatus = String(row?.matching_status || '').trim()
  if (matchingStatus === 'matched' && isCompleteFieldStatus(preview.field_status)) {
    return { ...preview.field_status }
  }

  const entityKind = String(row?.entity_kind || '').trim()
  const entityId = String(row?.entity_id || '').trim()
  const contactId = resolvePaymentContactId(row)
  const contactRequired = ['kunde', 'lieferant', 'mandant', 'subunternehmer'].includes(entityKind)
  const ibanAuthoritative =
    preview.invoice_optional === true &&
    (String(preview.match_source || row?.match_source || '') === 'counterparty_iban' ||
      (Boolean(row?.bank_account_id || preview.bank_account_id) &&
        Number(preview.match_score ?? row?.match_score ?? 0) >= 1))
  const invoiceOptional = ibanAuthoritative || Boolean(preview.invoice_optional ?? !row?.invoice_nr_extracted)

  const entityKindOk = entityKind && entityKind !== 'unknown'
  const entityIdOk = Boolean(entityId)
  const contactOk = Boolean(contactId)

  return {
    entity_kind: entityKindOk ? 'match' : 'no_match',
    entity_id: entityIdOk ? 'match' : 'pending',
    prematch_contact_id: !contactRequired ? 'none' : contactOk ? 'match' : entityIdOk ? 'pending' : 'no_match',
    bank_account_id: row?.bank_account_id
      ? 'match'
      : ['recorded', 'entity_recorded'].includes(row?.bank_account_display?.status)
        ? 'pending'
        : ['missing', 'incomplete', 'recorded_foreign'].includes(row?.bank_account_display?.status)
          || row?.suggested_bank_account
          ? 'pending'
          : 'no_match',
    "invoice_id": invoiceOptional ? 'none' : row?.invoice_id ? 'match' : 'pending',
    bb_posting_account: row?.bb_posting_account ? 'match' : 'pending',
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

function CsvCrossRefBlock({ row, csvRef, csvCandidates, csvStatus, busy, onLinkCsv, sourceLabelFn }) {
  return (
    <div className="mt-2 rounded border border-border-glow/30 bg-bg-base/20 p-2 text-[10px]">
      <p className="uppercase tracking-[0.14em] text-text-muted">CSV ↔ BB</p>
      <p className="mt-1 text-text-primary">{CSV_STATUS_LABELS[csvStatus] || csvStatus}</p>
      {csvRef ? (
        <>
          <p className="mt-1 text-text-muted">
            {csvRef.source_filename} ({csvRef.source_bank_profile})
            {csvRef.match_method ? ` · ${sourceLabelFn(csvRef.match_method)}` : ''}
            {csvRef.match_confidence != null ? ` · ${Math.round(Number(csvRef.match_confidence) * 100)}%` : ''}
          </p>
          {csvRef.counterparty_iban && (
            <p className="mt-0.5 text-text-muted">CSV-IBAN: {csvRef.counterparty_iban}</p>
          )}
          {csvRef.match_notes && <p className="mt-0.5 text-amber-200">{csvRef.match_notes}</p>}
        </>
      ) : csvCandidates.length > 0 ? (
        <div className="mt-1 space-y-1">
          <p className="text-text-muted">Mögliche CSV-Treffer (Cross-Match):</p>
          {csvCandidates.slice(0, 3).map((cand) => (
            <div key={cand.id} className="flex items-start justify-between gap-2 rounded border border-border-glow/20 px-2 py-1">
              <span className="min-w-0 text-text-primary">
                {cand.counterparty_name || '—'}
                {cand.candidate_confidence != null ? ` · ${Math.round(Number(cand.candidate_confidence) * 100)}%` : ''}
                {cand.source_filename ? ` · ${cand.source_filename}` : ''}
              </span>
              <button
                type="button"
                className="shrink-0 rounded border border-accent-soft/60 px-1.5 py-0.5 text-[9px] uppercase"
                disabled={busy || !row.queue_id}
                onClick={() => onLinkCsv?.(row, cand)}
              >
                Verknüpfen
              </button>
            </div>
          ))}
        </div>
      ) : csvStatus === 'missing' ? (
        <p className="mt-1 text-amber-200">Kein CSV-Pendant — Cross-Match offen.</p>
      ) : null}
    </div>
  )
}

export function PaymentStageMatchingColumn({
  row,
  entityChoices = [],
  contactChoices = [],
  postingAccountOptions = [],
  tableSelectClass,
  fieldStatus: fieldStatusProp,
  selectedCandidateKey = '',
  requestEntityLists,
  onSelectCandidate,
  onApplyCandidate,
  onPatch,
  onReclassify,
  onLinkCsv,
  onOpenCreateForm,
  onApplyWorkspaceAction,
  busy = false,
}) {
  const fieldStatus = fieldStatusProp || resolvePaymentFieldStatus(row)
  const allCandidates = row.match_candidates || []
  const candidates = allCandidates.filter((c) => c.source !== 'invoice_reference')
  const hasMulti = candidates.filter((c) => Number(c.score) >= 0.7).length >= 2
  const invoiceHints = row?.matching_reasons?.abgleich?.invoice_candidates || []
  const csvRef = row.csv_reference || null
  const csvCandidates = row.csv_candidates || []
  const csvStatus = row.csv_match_status || (csvRef ? csvRef.match_status : 'none')
  const contactId = resolvePaymentContactId(row, contactChoices)
  const preview = row?.payment_matching_preview || {}
  const entscheidung = row?.matching_reasons?.entscheidung || {}
  const postingSource = preview.bb_posting_account_source || entscheidung.bb_posting_account_source || null

  return (
    <div className="min-w-[280px] rounded border border-border-glow/40 bg-bg-base/15 p-2.5" onClick={(e) => e.stopPropagation()}>
      <p className="text-[10px] uppercase tracking-[0.18em] text-text-primary">Matching</p>

      <div className="mt-1">
        <MatchingFieldRow label={FIELD_LABELS.entity_kind} status={fieldStatus.entity_kind}>
          <select
            className={tableSelectClass}
            value={row.entity_kind || ''}
            disabled={busy}
            onFocus={requestEntityLists}
            onChange={(e) => onPatch?.(row.id, { entity_kind: e.target.value || null, entity_id: null, prematch_contact_id: null, prematch_contact_label: null })}
          >
            <option value="">Typ wählen…</option>
            {ENTITY_KIND_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>{opt.label}</option>
            ))}
          </select>
        </MatchingFieldRow>

        <MatchingFieldRow label={FIELD_LABELS.entity_id} status={fieldStatus.entity_id}>
          {row.entity_kind ? (
            <select
              className={tableSelectClass}
              value={row.entity_id || ''}
              disabled={busy || !row.entity_kind}
              onFocus={requestEntityLists}
              onChange={(e) => {
                const option = entityChoices.find((x) => String(x.value) === String(e.target.value))
                onPatch?.(row.id, {
                  entity_id: e.target.value || null,
                  prematch_contact_id: null,
                  prematch_contact_label: null,
                  entity_label: option?.label || null,
                })
              }}
            >
              <option value="">— Entität wählen —</option>
              {entityChoices.map((opt) => (
                <option key={opt.value} value={opt.value}>{opt.label}</option>
              ))}
            </select>
          ) : (
            <span className="text-[10px] text-text-muted">Zuerst Entitätstyp wählen</span>
          )}
        </MatchingFieldRow>

        <MatchingFieldRow label={FIELD_LABELS.prematch_contact_id} status={fieldStatus.prematch_contact_id}>
          {row.entity_kind && row.entity_id ? (
            <select
              className={tableSelectClass}
              value={contactId}
              disabled={busy}
              onFocus={requestEntityLists}
              onChange={(e) => {
                const option = contactChoices.find((x) => String(x.value) === String(e.target.value))
                onPatch?.(row.id, {
                  prematch_contact_id: e.target.value || null,
                  prematch_contact_label: option?.label || null,
                })
              }}
            >
              <option value="">{fieldStatus.prematch_contact_id === 'none' ? '— optional —' : '— Kontakt wählen —'}</option>
              {contactChoices.map((opt) => (
                <option key={opt.value} value={opt.value}>{opt.label}</option>
              ))}
            </select>
          ) : (
            <span className="text-[10px] text-text-muted">Zuerst Prematch-Entität wählen</span>
          )}
        </MatchingFieldRow>

        <MatchingFieldRow label={FIELD_LABELS.bb_posting_account} status={fieldStatus.bb_posting_account || 'pending'}>
          <select
            className={tableSelectClass}
            value={row.bb_posting_account || ''}
            disabled={busy}
            onChange={(e) => onPatch?.(row.id, { bb_posting_account: e.target.value || null })}
          >
            <option value="">— Buchungskonto —</option>
            {postingAccountOptions.map((opt) => (
              <option key={opt.value} value={opt.value}>{opt.label}</option>
            ))}
            {row.bb_posting_account
              && !postingAccountOptions.some((opt) => String(opt.value) === String(row.bb_posting_account))
              ? <option value={row.bb_posting_account}>{row.bb_posting_account}</option>
              : null}
          </select>
          {postingSource ? (
            <p className="mt-0.5 text-[9px] text-text-muted">Quelle: {postingSourceLabel(postingSource)}</p>
          ) : null}
        </MatchingFieldRow>
      </div>

      <div className="mt-2 rounded border border-border-glow/30 bg-bg-base/20 p-2 text-[10px]">
        <p className="uppercase tracking-[0.14em] text-text-muted">Treffer</p>
        <p className="mt-1 text-text-primary">
          {row.entity_label || entscheidung.entity_label || preview.prematch_contact_label || '—'}
          {row.match_score != null ? ` · ${Math.round(Number(row.match_score) * 100)}%` : ''}
        </p>
        {row.match_source && (
          <p className="mt-0.5 text-text-muted">Quelle: {sourceLabel(row.match_source)}</p>
        )}
      </div>

      <details className="mt-2 text-[10px]">
        <summary className="cursor-pointer uppercase tracking-wider text-text-muted">CSV · Bank · Aktionen</summary>
        <CsvCrossRefBlock
          row={row}
          csvRef={csvRef}
          csvCandidates={csvCandidates}
          csvStatus={csvStatus}
          busy={busy}
          onLinkCsv={onLinkCsv}
          sourceLabelFn={sourceLabel}
        />

        {invoiceHints.length > 0 && (
          <p className="mt-2 text-[10px] text-text-muted">
            Rechnungshinweis (Verwendungszweck):{' '}
            {invoiceHints.slice(0, 2).map((h) => h.invoice_nr || h.reference || h.label).filter(Boolean).join(' · ')}
            {' '}(nur Hinweis — IBAN/Entität maßgeblich)
          </p>
        )}

        {hasMulti && (
          <div className="mt-2 rounded border border-amber-400/40 bg-amber-400/10 p-2">
            <p className="uppercase tracking-wider text-amber-200">Multimatch</p>
            <div className="mt-1 space-y-1">
              {candidates.filter((c) => Number(c.score) >= 0.7).map((cand) => {
                const key = `${cand.kind}:${cand.id}:${cand.source}`
                return (
                  <label key={key} className="flex cursor-pointer items-start gap-2 rounded border border-border-glow/30 px-2 py-1">
                    <input
                      type="radio"
                      name={`candidate-${row.id}`}
                      checked={selectedCandidateKey === key}
                      onChange={() => onSelectCandidate?.(key, cand)}
                    />
                    <span>
                      {cand.label} · {sourceLabel(cand.source)} · {Math.round(Number(cand.score) * 100)}%
                    </span>
                  </label>
                )
              })}
            </div>
            <button
              type="button"
              className="mt-2 rounded border border-amber-400/50 px-2 py-1 uppercase"
              disabled={busy || !selectedCandidateKey}
              onClick={() => onApplyCandidate?.()}
            >
              Auswahl übernehmen
            </button>
          </div>
        )}

        {formatCommitBlockers(row.blocking_reasons) !== '—' ? (
          <p className="mt-2 text-text-muted">Commit blockiert: {formatCommitBlockers(row.blocking_reasons)}</p>
        ) : null}
        {formatReviewHints(row.blocking_reasons) !== '—' ? (
          <p className="mt-2 text-warning">Hinweis: {formatReviewHints(row.blocking_reasons)}</p>
        ) : null}
        <button
          type="button"
          className="mt-2 rounded border border-border-glow/50 px-2 py-1 uppercase tracking-wider"
          disabled={busy}
          onClick={() => onReclassify?.(row.id)}
        >
          Matching neu berechnen
        </button>
      </details>

      <details className="mt-2 text-[10px]">
        <summary className="cursor-pointer uppercase tracking-wider text-text-muted">Classification Workspace</summary>
        <div className="mt-2">
          <PaymentClassificationWorkspace
            row={row}
            onOpenCreateForm={(action) => onOpenCreateForm?.(row, action)}
            onApplyAction={(payload) => onApplyWorkspaceAction?.(row, payload)}
          />
        </div>
      </details>
    </div>
  )
}

export function paymentMatchPercents(row) {
  const preview = row?.payment_matching_preview || {}
  const fieldStatus = preview.field_status || resolvePaymentFieldStatus(row)
  const ibanAuthoritative =
    preview.invoice_optional === true &&
    (String(preview.match_source || row?.match_source || '') === 'counterparty_iban' ||
      (Boolean(row?.bank_account_id || preview.bank_account_id) &&
        Number(preview.match_score ?? row?.match_score ?? 0) >= 1))
  const entityKeys = ['entity_kind', 'entity_id']
  const contactKeys = fieldStatus.prematch_contact_id === 'none' ? [] : ['prematch_contact_id']
  const invoiceKeys =
    ibanAuthoritative || fieldStatus.invoice_id === 'none' ? [] : ['invoice_id']

  const scoreKey = (keys) => {
    if (!keys.length) return 100
    let score = 0
    for (const key of keys) {
      const st = String(fieldStatus[key] || 'pending').toLowerCase()
      if (st === 'match' || st === 'none') score += 1
      else if (st === 'pending') score += 0.5
    }
    return Math.round((score / keys.length) * 100)
  }

  return {
    entityPercent: preview.entity_percent ?? scoreKey(entityKeys),
    contactPercent: preview.contact_percent ?? scoreKey(contactKeys),
    bankPercent: preview.bank_percent ?? (row?.bank_account_id ? 100 : 0),
    invoicePercent: preview.invoice_percent ?? scoreKey(invoiceKeys),
    matchPercent: preview.match_percent ?? scoreKey(PAYMENT_MATCH_KEYS.filter((k) => fieldStatus[k] !== 'none')),
  }
}
