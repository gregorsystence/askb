function barTone(percent) {
  if (percent >= 86) return 'bg-emerald-500'
  if (percent >= 55) return 'bg-amber-400'
  return 'bg-rose-500'
}

function MatchBar({ label, percent, detail }) {
  const safe = Math.max(0, Math.min(100, Number(percent) || 0))
  return (
    <div className="mt-1.5">
      <div className="mb-0.5 flex items-center justify-between text-[10px] text-text-muted">
        <span>{label}</span>
        <span>{safe}%</span>
      </div>
      <div className="h-1.5 w-full rounded bg-bg-base/60">
        <div className={`h-1.5 rounded transition-all duration-500 ${barTone(safe)}`} style={{ width: `${safe}%` }} />
      </div>
      {detail ? <p className="mt-0.5 truncate text-[9px] text-text-faint">{detail}</p> : null}
    </div>
  )
}

function ampel(status) {
  if (status === 'matched' || status === 'linked' || status === 'ready') return 'bg-emerald-400'
  if (status === 'needs_review' || status === 'suggested' || status === 'hint') return 'bg-amber-400'
  if (status === 'conflict') return 'bg-rose-500'
  return 'bg-rose-400'
}

const BLOCKER_LABELS = {
  entity_missing: 'Entität fehlt',
  entity_needs_review: 'Entität prüfen',
  multiple_entity_candidates: 'Mehrere Treffer',
  bank_account_missing: 'Bankkonto fehlt',
  bank_account_unlinked: 'IBAN nicht verknüpft',
  direction_missing: 'Richtung fehlt',
  invoice_entity_conflict: 'Rechnung vs Entität Konflikt',
  manual_entity_required: 'Entität manuell wählen',
  manual_incomplete: 'Manuell unvollständig',
  prematch_contact_missing: 'Kontakt fehlt',
}

export const PAYMENT_SOFT_COMMIT_REASONS = new Set([
  'bank_account_missing',
  'bank_account_unlinked',
  'entity_needs_review',
  'multiple_entity_candidates',
  'prematch_contact_missing',
  'invoice_entity_conflict',
])

function partitionBlockingReasons(reasons) {
  const list = Array.isArray(reasons) ? reasons : []
  const commitBlockers = list.filter((r) => !PAYMENT_SOFT_COMMIT_REASONS.has(r))
  const reviewHints = list.filter((r) => PAYMENT_SOFT_COMMIT_REASONS.has(r))
  return { commitBlockers, reviewHints }
}

export function formatBlockingReasons(reasons) {
  if (!reasons?.length) return '—'
  return reasons.map((r) => BLOCKER_LABELS[r] || r).join(' · ')
}

export function formatCommitBlockers(reasons) {
  const { commitBlockers } = partitionBlockingReasons(reasons)
  return formatBlockingReasons(commitBlockers)
}

export function formatReviewHints(reasons) {
  const { reviewHints } = partitionBlockingReasons(reasons)
  if (!reviewHints.length) return '—'
  return reviewHints.map((r) => BLOCKER_LABELS[r] || r).join(' · ')
}

function commitDetail(row) {
  if (row.commit_eligible) {
    const hints = formatReviewHints(row.blocking_reasons)
    return hints !== '—' ? `bereit · ${hints}` : 'bereit'
  }
  const blockers = formatCommitBlockers(row.blocking_reasons)
  return blockers !== '—' ? blockers : 'blockiert'
}

export function PaymentAmpelDots({ entityStatus, bankStatus, invoiceStatus, commitEligible }) {
  return (
    <div className="flex items-center gap-1.5" title="Entität / Bank / Rechnung / Commit">
      <span className={`inline-block h-2.5 w-2.5 rounded-full ${ampel(entityStatus)}`} title="Entität" />
      <span className={`inline-block h-2.5 w-2.5 rounded-full ${ampel(bankStatus === 'linked' ? 'linked' : bankStatus === 'suggested' ? 'suggested' : 'missing')}`} title="Bankkonto" />
      <span className={`inline-block h-2.5 w-2.5 rounded-full ${ampel(invoiceStatus || 'none')}`} title="Rechnung" />
      <span className={`inline-block h-2.5 w-2.5 rounded-full ${commitEligible ? 'bg-emerald-400' : 'bg-rose-400'}`} title="Commit" />
    </div>
  )
}

function invoicePercent(row) {
  const ampelSignals = row.field_signals?.ampel || {}
  const invoice = ampelSignals.invoice || row.field_signals?.invoice
  if (invoice === 'matched') return 100
  if (invoice === 'hint') return 65
  if (invoice === 'conflict') return 25
  if (row.invoice_id || row.invoice_nr_extracted) return 90
  return 0
}

export function PaymentMatchBars({ row }) {
  const entityPct =
    row.matching_status === 'matched'
      ? Math.round((Number(row.match_score) || 1) * 100)
      : row.matching_status === 'needs_review'
        ? Math.round((Number(row.match_score) || 0.7) * 100)
        : 0
  const bankPct = row.bank_account_status === 'linked' ? 100 : row.bank_account_status === 'suggested' ? 55 : 0
  const invPct = invoicePercent(row)
  const commitPct = row.commit_eligible ? 100 : 0
  return (
    <div className="rounded border border-border-glow/30 bg-bg-base/20 p-1.5">
      <MatchBar label="Entität" percent={entityPct} detail={row.entity_label || row.counterparty_name || '—'} />
      <MatchBar label="Bankkonto" percent={bankPct} detail={row.bank_account_status || 'missing'} />
      <MatchBar label="Rechnung" percent={invPct} detail={row.invoice_nr_extracted || row.field_signals?.invoice || 'none'} />
      <MatchBar label="Commit" percent={commitPct} detail={commitDetail(row)} />
    </div>
  )
}
