import { MatchTrafficLight } from '../mailstage/MatchTrafficLight'
import { formatIbanDisplay } from '../../lib/ibanUtils'
import { shortBankName } from '../../lib/paymentBankDisplay'
import { resolveStageBankTrafficStatus, shouldShowBankReviewButton } from './PaymentStageBankCell'

function banknameForRow(row) {
  const display = row?.bank_account_display
  const raw = display?.bankname
  return raw ? shortBankName(raw) : '—'
}

function ibanForRow(row) {
  const display = row?.bank_account_display
  return formatIbanDisplay(display?.iban || row?.counterparty_iban)
}

/** Committed payment list: bank name (line 1) + IBAN small (line 2). */
export function PaymentCommittedBankCell({ row, onAddBank, busy = false }) {
  const display = row?.bank_account_display
  const bankname = banknameForRow(row)
  const iban = ibanForRow(row)
  const hasEntity = Boolean(row?.entity_kind && row?.entity_id)
  const canAddBank = hasEntity && shouldShowBankReviewButton(row)
  const missingEntity = Boolean(row?.counterparty_iban) && !hasEntity && shouldShowBankReviewButton(row)

  return (
    <div className="space-y-0.5" onClick={(e) => e.stopPropagation()}>
      <div className="flex items-start gap-1.5">
        <MatchTrafficLight status={resolveStageBankTrafficStatus(row)} />
        <div className="min-w-0">
          <p className="text-xs leading-snug text-text-primary">{bankname}</p>
          <p className="font-mono text-[10px] leading-snug text-text-faint break-all">{iban || '—'}</p>
          {display?.is_inhaber_private ? (
            <p className="text-[10px] text-warning/90">Privatkonto</p>
          ) : null}
          {canAddBank ? (
            <button
              type="button"
              className="mt-1 rounded border border-accent-soft/60 px-1.5 py-0.5 text-[9px] uppercase tracking-[0.12em] text-text-primary"
              disabled={busy}
              onClick={() => onAddBank?.(row)}
            >
              Bank hinzufügen
            </button>
          ) : null}
          {missingEntity ? (
            <p className="mt-1 text-[10px] text-text-muted" title="Entität der Zahlung zuordnen">
              Zuerst Entität zuordnen
            </p>
          ) : null}
        </div>
      </div>
    </div>
  )
}

export function buildBankModalInitialValues(row) {
  const display = row?.bank_account_display || {}
  return {
    iban: display.iban || row?.counterparty_iban || '',
    bic: display.bic || row?.counterparty_bic || '',
    bankname: display.bankname || '',
    account_holder_name: display.account_holder_name || row?.account_holder_name || row?.counterparty_name || '',
  }
}
