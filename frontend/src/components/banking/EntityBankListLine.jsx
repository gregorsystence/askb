import { formatIbanDisplay } from '../../lib/ibanUtils'

/** Bankverbindung block for entity list tables/cards. */
export function EntityBankListLine({ bank, className = '', showLabel = false }) {
  if (!bank) {
    if (showLabel) {
      return (
        <div className={className}>
          <p className="text-[10px] uppercase tracking-[0.12em] text-text-muted">Bankverbindung</p>
          <p className="mt-1 text-xs text-text-muted">—</p>
        </div>
      )
    }
    return <span className={`text-xs text-text-muted ${className}`.trim()}>—</span>
  }

  const iban = formatIbanDisplay(bank.iban)
  const bankLabel = bank.bankname || bank.bic || bank.account_holder_name || '—'

  return (
    <div className={`space-y-0.5 ${className}`.trim()}>
      {showLabel && (
        <p className="text-[10px] uppercase tracking-[0.12em] text-text-muted">Bankverbindung</p>
      )}
      <p className="font-mono text-xs leading-snug text-text-primary break-all">{iban || '—'}</p>
      <p className="text-xs text-text-primary">{bankLabel}</p>
    </div>
  )
}
