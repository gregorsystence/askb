/** Shared bank accounts table for entity detail panels (Mandant, Subunternehmer, …). */
export function isBankAccountIncomplete(bank) {
  const iban = String(bank?.iban || '').trim()
  const bankname = String(bank?.bankname || '').trim()
  const bic = String(bank?.bic || '').trim()
  return Boolean(iban && (!bankname || !bic))
}

export function EntityBanksTable({ banks = [] }) {
  if (!banks.length) {
    return <p className="mt-2 text-xs text-text-muted">Keine Bankverbindungen hinterlegt.</p>
  }

  const hasIncomplete = banks.some(isBankAccountIncomplete)

  return (
    <div className="mt-2">
      {hasIncomplete ? (
        <p className="mb-1 text-[10px] text-amber-200">
          Einige Konten sind unvollständig (Bankname/BIC fehlt) — im Modal ergänzen.
        </p>
      ) : null}
      <div className="overflow-x-auto">
        <table className="w-full min-w-[420px] border-collapse text-xs">
          <thead>
            <tr className="border-b border-border-glow/40 text-left text-[10px] uppercase tracking-[0.14em] text-text-muted">
              <th className="px-1 py-2 font-normal">Bank</th>
              <th className="px-1 py-2 font-normal">IBAN</th>
              <th className="px-1 py-2 font-normal">BLZ</th>
              <th className="px-1 py-2 font-normal">Aktiv</th>
            </tr>
          </thead>
          <tbody>
            {banks.map((bank) => (
              <tr key={bank.id} className="border-b border-border-glow/20 text-text-primary">
                <td className="px-1 py-2 align-top">
                  {bank.bankname || '—'}
                  {isBankAccountIncomplete(bank) ? (
                    <span className="ml-1 text-[9px] text-amber-200">unvollständig</span>
                  ) : null}
                </td>
                <td className="px-1 py-2 align-top break-all">{bank.iban || '—'}</td>
                <td className="px-1 py-2 align-top">{bank.blz || '—'}</td>
                <td className="px-1 py-2 align-top">{bank.is_active !== false ? 'ja' : 'nein'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
