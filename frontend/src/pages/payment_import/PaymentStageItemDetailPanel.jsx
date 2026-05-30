import { formatEuroDE } from '../../lib/currencyFormat'
import {
  paymentPartyDirectionLabel,
  resolveCounterpartyAccountHolder,
  resolvePaymentParties,
} from '../../lib/paymentPartyDisplay'

function clip(value, max = 120) {
  const text = String(value || '').trim()
  if (!text) return '—'
  if (text.length <= max) return text
  return `${text.slice(0, max)}…`
}

export function PaymentStageItemDetailPanel({ row, bundle }) {
  const abgleich = bundle?.abgleich
  const parties = resolvePaymentParties(row)
  const counterpartyHolder = resolveCounterpartyAccountHolder(row)
  return (
    <div className="rounded border border-border-glow/40 bg-bg-base/20 p-3">
      <p className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Buchungsdetails</p>
      <dl className="mt-2 space-y-1 text-xs">
        <div className="flex justify-between gap-2">
          <dt className="text-text-muted">Datum</dt>
          <dd>{row.booking_date || '—'}</dd>
        </div>
        <div className="flex justify-between gap-2">
          <dt className="text-text-muted">Betrag</dt>
          <dd>{row.amount != null ? formatEuroDE(row.amount) : '—'}</dd>
        </div>
        <div className="flex justify-between gap-2">
          <dt className="text-text-muted">Richtung</dt>
          <dd>{paymentPartyDirectionLabel(row.direction) || row.direction || '—'}</dd>
        </div>
        <div className="flex justify-between gap-2">
          <dt className="text-text-muted">Absender</dt>
          <dd>{parties.sender || '—'}</dd>
        </div>
        <div className="flex justify-between gap-2">
          <dt className="text-text-muted">Empfänger</dt>
          <dd>{parties.receiver || '—'}</dd>
        </div>
        {counterpartyHolder && (
          <div className="flex justify-between gap-2">
            <dt className="text-text-muted">Kontoinhaber (Gegenseite)</dt>
            <dd>{counterpartyHolder}</dd>
          </div>
        )}
        <div className="flex justify-between gap-2">
          <dt className="text-text-muted">Entität</dt>
          <dd>{row.entity_label || row.entity_kind || '—'}</dd>
        </div>
        <div className="flex justify-between gap-2">
          <dt className="text-text-muted">IBAN</dt>
          <dd className="font-mono text-[10px]">{row.counterparty_iban || '—'}</dd>
        </div>
        <div className="flex justify-between gap-2">
          <dt className="text-text-muted">BB-ID</dt>
          <dd className="font-mono text-[10px]">{row.bb_external_id || '—'}</dd>
        </div>
      </dl>
      <p className="mt-3 text-[10px] uppercase tracking-[0.16em] text-text-muted">Verwendungszweck</p>
      <p className="mt-1 whitespace-pre-wrap text-xs text-text-primary">{clip(row.purpose, 480)}</p>
      {abgleich?.text_blob && abgleich.text_blob !== row.purpose && (
        <>
          <p className="mt-3 text-[10px] uppercase tracking-[0.16em] text-text-muted">Abgleich-Text</p>
          <p className="mt-1 whitespace-pre-wrap text-xs text-text-muted">{clip(abgleich.text_blob, 480)}</p>
        </>
      )}
    </div>
  )
}
