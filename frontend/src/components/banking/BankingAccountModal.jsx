import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { bankingAccountsApi } from '../../lib/api'

/** Popup to add/edit banking account via unified banking_accounts API. */
export function BankingAccountModal({ ownerKind, ownerId, onClose, onSaved }) {
  const qc = useQueryClient()
  const [form, setForm] = useState({
    bankname: '',
    blz: '',
    iban: '',
    bic: '',
    account_holder_name: '',
  })

  const listQuery = useQuery({
    queryKey: ['banking-accounts', ownerKind, ownerId],
    queryFn: () => bankingAccountsApi.list({ owner_kind: ownerKind, owner_id: ownerId }),
    enabled: Boolean(ownerKind && ownerId),
  })

  const createMutation = useMutation({
    mutationFn: (payload) => bankingAccountsApi.create(payload),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['banking-accounts', ownerKind, ownerId] })
      onSaved?.()
      onClose?.()
    },
  })

  if (!ownerKind || !ownerId) return null

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
      <div className="w-full max-w-lg rounded border border-border-glow/50 bg-bg-elev p-4 shadow-xl">
        <p className="text-sm font-semibold text-text-primary">Bankverbindung</p>
        <div className="mt-3 grid gap-2">
          {['bankname', 'blz', 'iban', 'bic', 'account_holder_name'].map((key) => (
            <input
              key={key}
              className="rounded border border-border-glow/40 bg-bg-base px-2 py-1 text-sm"
              placeholder={key}
              value={form[key]}
              onChange={(e) => setForm({ ...form, [key]: e.target.value })}
            />
          ))}
        </div>
        {(listQuery.data || []).length > 0 ? (
          <ul className="mt-3 max-h-32 overflow-auto text-xs text-text-muted">
            {listQuery.data.map((row) => (
              <li key={row.id}>{row.iban || row.bankname || row.id}</li>
            ))}
          </ul>
        ) : null}
        <div className="mt-4 flex justify-end gap-2">
          <button type="button" className="rounded border px-3 py-1 text-xs" onClick={onClose}>
            Abbrechen
          </button>
          <button
            type="button"
            className="rounded border border-accent-soft/60 px-3 py-1 text-xs uppercase"
            onClick={() =>
              createMutation.mutate({
                owner_kind: ownerKind,
                owner_id: ownerId,
                ...form,
              })
            }
          >
            Speichern
          </button>
        </div>
      </div>
    </div>
  )
}
