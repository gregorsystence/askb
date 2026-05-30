import { MatchTrafficLight } from '../mailstage/MatchTrafficLight'
import { formatIbanDisplay } from '../../lib/ibanUtils'

const STATUS_LABELS = {
  linked: 'Verknüpft',
  recorded: 'In DB erfasst',
  entity_recorded: 'Entität erfasst',
  missing: 'Neu anlegen',
  incomplete: 'Unvollständig — Bank prüfen',
  recorded_foreign: 'IBAN fremder Owner — Bank prüfen',
}

export function resolveStageBankTrafficStatus(row) {
  const display = row?.bank_account_display
  const status = display?.status
  const effectiveBankId = row?.bank_account_id || display?.bank_account_id
  if (effectiveBankId && status === 'linked') return 'match'
  if (status === 'recorded' || status === 'entity_recorded') return 'match'
  if (['missing', 'incomplete', 'recorded_foreign'].includes(status)) return 'pending'
  if (row?.suggested_bank_account?.existing_account_id) return 'pending'
  const iban = display?.iban || row?.counterparty_iban || row?.suggested_bank_account?.iban
  if (iban) return 'pending'
  return 'no_match'
}

/** Show bank review CTA when IBAN exists but bank is missing, incomplete, or foreign-owned. */
export function shouldShowBankReviewButton(row) {
  const display = row?.bank_account_display
  const iban = display?.iban || row?.counterparty_iban || row?.suggested_bank_account?.iban
  if (!String(iban || '').trim()) return false
  const status = display?.status
  if (['missing', 'incomplete', 'recorded_foreign'].includes(status)) return true
  const effectiveBankId = row?.bank_account_id || display?.bank_account_id
  if (effectiveBankId && status === 'linked') return false
  if (status === 'recorded' || status === 'entity_recorded') return false
  if (row?.suggested_bank_account?.existing_account_id) return false
  return !effectiveBankId
}

/** Stage-1 list cell: IBAN + bank name + erfasst/verknüpft status. */
export function PaymentStageBankCell({ row, onOpenBankReview, busy = false }) {
  const display = row?.bank_account_display
  const iban = formatIbanDisplay(display?.iban || row?.counterparty_iban)
  const bankname = display?.bankname || row?.suggested_bank_account?.bankname || '—'
  const linked = Boolean(row?.bank_account_id && display?.status === 'linked')
  const status = linked ? 'linked' : (display?.status || (row?.counterparty_iban ? 'missing' : 'none'))
  const statusLabel = STATUS_LABELS[status] || (row?.counterparty_iban ? 'Prüfen' : '—')
  const showBankReview = shouldShowBankReviewButton(row)
  const statusClass =
    status === 'linked'
      ? 'text-emerald-200'
      : status === 'recorded' || status === 'entity_recorded'
        ? 'text-amber-200'
        : 'text-text-muted'

  return (
    <div className="space-y-0.5">
      <div className="flex items-start gap-1.5">
        <MatchTrafficLight status={resolveStageBankTrafficStatus(row)} />
        <div className="min-w-0">
          <p className="font-mono text-xs leading-snug text-text-primary break-all">{iban || '—'}</p>
          <p className="text-[10px] text-text-primary">{bankname}</p>
          {display?.is_inhaber_private ? (
            <p className="text-[10px] text-warning/90">Privatkonto</p>
          ) : null}
          <p className={`text-[10px] ${statusClass}`}>{statusLabel}</p>
          {showBankReview ? (
            <button
              type="button"
              className="mt-1 rounded border border-accent-soft/60 px-1.5 py-0.5 text-[9px] uppercase tracking-[0.12em] text-text-primary"
              disabled={busy}
              onClick={(e) => {
                e.stopPropagation()
                onOpenBankReview?.(row.id)
              }}
            >
              Bank prüfen
            </button>
          ) : null}
        </div>
      </div>
    </div>
  )
}
