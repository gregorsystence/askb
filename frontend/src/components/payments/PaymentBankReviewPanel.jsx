import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { bankingAccountsApi } from '../../lib/api'
import { BankingAccountModal } from '../banking/BankingAccountModal'

const OWNER_KIND_MAP = {
  subunternehmer: 'contractor',
  lieferant: 'supplier',
  kunde: 'customer',
  mandant: 'mandant',
}

export function PaymentBankReviewPanel({
  row,
  onLinkBank,
  onDismiss,
  busy = false,
}) {
  const [showCreate, setShowCreate] = useState(false)
  const ownerKind = OWNER_KIND_MAP[row.entity_kind] || row.entity_kind
  const ownerId = row.entity_id

  const banksQuery = useQuery({
    queryKey: ['banking-accounts', ownerKind, ownerId],
    queryFn: () => bankingAccountsApi.list({ owner_kind: ownerKind, owner_id: ownerId }),
    enabled: Boolean(ownerKind && ownerId),
  })

  const suggested = row.suggested_bank_account || {}

  if (!row.entity_kind || !row.entity_id) {
    return (
      <div className="rounded border border-border-glow/40 bg-bg-base/20 p-3 text-xs text-text-muted">
        Entität zuerst manuell wählen, dann Bank prüfen.
      </div>
    )
  }

  return (
    <div className="rounded border border-border-glow/40 bg-bg-base/20 p-3">
      <p className="text-[10px] uppercase tracking-wider text-text-muted">Bank prüfen (manuell)</p>
      <div className="mt-2 grid gap-1 text-xs">
        <p>Gegenseite (BB): {row.counterparty_name || '—'}</p>
        <p>Kontoinhaber: {row.account_holder_name || suggested.account_holder_name || row.counterparty_name || '—'}</p>
        <p>Entität: {row.entity_label || '—'}</p>
      </div>

      {(banksQuery.data || []).length > 0 && (
        <div className="mt-3">
          <p className="text-[10px] uppercase text-text-muted">Bestehende Konten</p>
          <ul className="mt-1 space-y-1">
            {(banksQuery.data || []).map((bank) => (
              <li key={bank.id} className="flex items-center justify-between gap-2 rounded border border-border-glow/30 px-2 py-1 text-xs">
                <span className="font-mono">{bank.iban || bank.id}</span>
                <span className="truncate text-text-muted">{bank.account_holder_name || '—'}</span>
                <button
                  type="button"
                  className="shrink-0 underline"
                  disabled={busy}
                  onClick={() => onLinkBank?.(bank.id)}
                >
                  Verknüpfen
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="mt-3 flex flex-wrap gap-2">
        <button
          type="button"
          className="rounded border border-border-glow/50 px-2 py-1 text-[10px] uppercase"
          disabled={busy}
          onClick={() => setShowCreate(true)}
        >
          Neues Konto anlegen
        </button>
        <button
          type="button"
          className="rounded border border-border-glow/30 px-2 py-1 text-[10px] uppercase text-text-muted"
          disabled={busy}
          onClick={() => onDismiss?.()}
        >
          Später
        </button>
      </div>

      {showCreate && (
        <BankingAccountModal
          ownerKind={ownerKind}
          ownerId={ownerId}
          initialValues={{
            iban: suggested.iban || row.counterparty_iban || '',
            bic: suggested.bic || row.counterparty_bic || '',
            account_holder_name: suggested.account_holder_name || row.counterparty_name || '',
          }}
          onClose={() => setShowCreate(false)}
          onSaved={(account) => {
            setShowCreate(false)
            if (account?.id) onLinkBank?.(account.id)
          }}
        />
      )}
    </div>
  )
}
