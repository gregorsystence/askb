import { formatEuroDE } from '../../lib/currencyFormat'

function clipIban(iban) {
  const t = String(iban || '').replace(/\s+/g, '')
  if (t.length <= 16) return t || '—'
  return `${t.slice(0, 4)} … ${t.slice(-4)}`
}

function FieldRow({ label, value }) {
  return (
    <div>
      <dt className="text-text-muted">{label}</dt>
      <dd>{value || '—'}</dd>
    </div>
  )
}

export function PaymentDataTakeoverPanel({ row, bundle }) {
  const ziel = bundle?.ziel || {}
  const abgleich = bundle?.abgleich || {}
  const entscheidung = bundle?.entscheidung || {}

  const source = row || ziel
  const entityLabel = entscheidung.entity_label || ziel.entity_label || source.entity_label
  const invoiceRef = entscheidung.invoice_nr_extracted || ziel.invoice_nr_extracted || source.invoice_nr_extracted
  const postingAccount = ziel.bb_posting_account || source.bb_posting_account

  return (
    <div className="space-y-3">
      <div className="rounded border border-border-glow/40 bg-bg-base/20 p-3">
        <div className="flex items-center justify-between gap-2">
          <p className="text-[10px] uppercase tracking-wider text-text-muted">Ziel (Commit-Vorschau)</p>
          {entscheidung.review_complete || row?.review_complete ? (
            <span className="rounded bg-emerald-500/20 px-2 py-0.5 text-[10px] uppercase text-emerald-200">Review bereit</span>
          ) : (
            <span className="rounded bg-amber-500/20 px-2 py-0.5 text-[10px] uppercase text-amber-200">Unvollständig</span>
          )}
        </div>
        <dl className="mt-2 grid gap-1 text-xs md:grid-cols-2">
          <FieldRow label="Datum" value={ziel.booking_date || source.booking_date} />
          <FieldRow label="Betrag" value={source.amount != null ? formatEuroDE(source.amount) : null} />
          <FieldRow label="Richtung" value={ziel.direction || source.direction} />
          <FieldRow label="Gegenseite" value={ziel.counterparty_name || source.counterparty_name} />
          <FieldRow label="Gegen-IBAN" value={<span className="font-mono">{clipIban(ziel.counterparty_iban || source.counterparty_iban)}</span>} />
          <FieldRow label="Eigen-IBAN" value={<span className="font-mono">{clipIban(source.own_iban)}</span>} />
          <FieldRow label="Entität" value={entityLabel} />
          <FieldRow label="Bank" value={ziel.bank_account_id || source.bank_account_id ? 'Verknüpft' : 'Offen'} />
          <FieldRow label="Rechnungsref." value={invoiceRef} />
          <FieldRow label="Buchungskonto" value={postingAccount || '—'} />
          <div className="md:col-span-2">
            <dt className="text-text-muted">Verwendungszweck</dt>
            <dd>{ziel.purpose || source.purpose || '—'}</dd>
          </div>
        </dl>
      </div>

      {abgleich.entity_candidates?.length > 0 && (
        <div className="rounded border border-border-glow/30 bg-bg-base/10 p-3">
          <p className="text-[10px] uppercase tracking-wider text-text-muted">Abgleich (frozen)</p>
          <ul className="mt-2 space-y-1 text-[10px] text-text-muted">
            {(abgleich.entity_candidates || []).slice(0, 6).map((c) => (
              <li key={`${c.kind}:${c.id}:${c.source}`}>
                {c.label} · {c.kind} · {c.source} · {Math.round(Number(c.score || 0) * 100)}%
              </li>
            ))}
          </ul>
          {(abgleich.invoice_candidates || []).length > 0 && (
            <>
              <p className="mt-2 text-[10px] uppercase tracking-wider text-text-muted">Rechnungs-Kandidaten</p>
              <ul className="mt-1 space-y-1 text-[10px]">
                {abgleich.invoice_candidates.slice(0, 4).map((c) => (
                  <li key={`inv:${c.invoice_id || c.reference}`}>
                    {c.invoice_nr || c.reference} · {c.label} · {Math.round(Number(c.score || 0) * 100)}%
                  </li>
                ))}
              </ul>
            </>
          )}
        </div>
      )}
    </div>
  )
}
