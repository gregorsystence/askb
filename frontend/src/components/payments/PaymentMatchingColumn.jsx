import { PaymentAmpelDots, formatBlockingReasons } from './PaymentMatchBars'
import { PaymentSearchSelect } from './PaymentSearchSelect'

const ENTITY_KIND_OPTIONS = [
  { value: 'subunternehmer', label: 'Subunternehmer' },
  { value: 'lieferant', label: 'Lieferant' },
  { value: 'kunde', label: 'Kunde' },
  { value: 'mandant', label: 'Mandant' },
  { value: 'finanzamt', label: 'Finanzamt' },
  { value: 'other_contact', label: 'Sonstiger Kontakt' },
]

const SOURCE_LABELS = {
  counterparty_iban: 'IBAN',
  buzzword_db: 'Buzzword',
  invoice_reference: 'Rechnung',
  manual: 'Manuell',
}

function sourceLabel(source) {
  return SOURCE_LABELS[source] || source || '—'
}

export function PaymentMatchingColumn({
  row,
  entityOptions = [],
  selectedCandidateKey = '',
  onSelectCandidate,
  onApplyCandidate,
  onPatchEntity,
  onReclassify,
  busy = false,
}) {
  const candidates = row.match_candidates || []
  const hasMulti = candidates.filter((c) => Number(c.score) >= 0.7).length >= 2

  return (
    <div className="rounded border border-border-glow/40 bg-bg-base/20 p-3">
      <div className="flex items-center justify-between gap-2">
        <p className="text-[10px] uppercase tracking-wider text-text-muted">Matching</p>
        <PaymentAmpelDots
          entityStatus={row.matching_status}
          bankStatus={row.bank_account_status}
          invoiceStatus={row.field_signals?.invoice || row.field_signals?.ampel?.invoice}
          commitEligible={row.commit_eligible}
        />
      </div>

      <div className="mt-2 grid gap-2 text-xs">
        <div>
          <label className="text-[10px] text-text-muted">Entitätstyp</label>
          <select
            className="askb-input mt-0.5 w-full text-xs"
            value={row.entity_kind || ''}
            disabled={busy}
            onChange={(e) => onPatchEntity?.({ entity_kind: e.target.value || null, entity_id: null })}
          >
            <option value="">Typ wählen…</option>
            {ENTITY_KIND_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>{opt.label}</option>
            ))}
          </select>
        </div>

        {row.entity_kind && (
          <div>
            <label className="text-[10px] text-text-muted">Entität (manuell)</label>
            <PaymentSearchSelect
              options={entityOptions}
              value={row.entity_id || ''}
              disabled={busy}
              placeholder="Entität suchen…"
              onChange={(entityId) => onPatchEntity?.({ entity_id: entityId || null })}
            />
          </div>
        )}

        <div className="flex flex-wrap gap-2 text-[10px] text-text-muted">
          <span>Quelle: {sourceLabel(row.match_source)}</span>
          {row.match_score != null && <span>Score: {Math.round(Number(row.match_score) * 100)}%</span>}
        </div>

        {hasMulti && (
          <div className="rounded border border-amber-400/40 bg-amber-400/10 p-2">
            <p className="text-[10px] uppercase tracking-wider text-amber-200">Multimatch — Auswahl erforderlich</p>
            <div className="mt-2 space-y-1">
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
                      <span className="font-medium">{cand.label}</span>
                      {' · '}
                      {ENTITY_KIND_OPTIONS.find((o) => o.value === cand.kind)?.label || cand.kind}
                      {' · '}
                      {sourceLabel(cand.source)}
                      {' · '}
                      {Math.round(Number(cand.score) * 100)}%
                      {cand.invoice_nr && ` · Rechnung ${cand.invoice_nr}`}
                    </span>
                  </label>
                )
              })}
            </div>
            <button
              type="button"
              className="mt-2 rounded border border-amber-400/50 px-2 py-1 text-[10px] uppercase"
              disabled={busy || !selectedCandidateKey}
              onClick={() => onApplyCandidate?.()}
            >
              Auswahl übernehmen
            </button>
          </div>
        )}

        <p className="text-[10px] text-text-muted">Blocker: {formatBlockingReasons(row.blocking_reasons)}</p>

        <button
          type="button"
          className="rounded border border-border-glow/50 px-2 py-1 text-[10px] uppercase"
          disabled={busy}
          onClick={() => onReclassify?.()}
        >
          Matching neu berechnen
        </button>
      </div>
    </div>
  )
}
