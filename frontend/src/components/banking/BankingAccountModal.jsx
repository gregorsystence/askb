import { useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'

import { bankingAccountsApi } from '../../lib/api'
import { BankAccountEnrichmentForm, readableError } from './BankAccountEnrichmentForm'

/**
 * Entity bank modal — full IBAN/BIC enrichment form (shared with payment bank review).
 */
export function BankingAccountModal({
  ownerKind,
  ownerId,
  initialValues = {},
  onClose,
  onSaved,
}) {
  const hintsQuery = useQuery({
    queryKey: ['entity-bank-hints', ownerKind, ownerId],
    queryFn: () => bankingAccountsApi.entityBankHints({ entity_kind: ownerKind, entity_id: ownerId }),
    enabled: Boolean(ownerKind && ownerId),
    staleTime: 60_000,
  })

  const mergedInitial = useMemo(
    () => ({
      bankname: initialValues.bankname || hintsQuery.data?.bankname || '',
      blz: initialValues.blz || hintsQuery.data?.blz || '',
      iban: initialValues.iban || hintsQuery.data?.iban || '',
      bic: initialValues.bic || hintsQuery.data?.bic || '',
      account_holder_name:
        initialValues.account_holder_name
        || hintsQuery.data?.account_holder_name_hint
        || '',
    }),
    [hintsQuery.data, initialValues],
  )

  const [saveError, setSaveError] = useState('')

  if (!ownerKind || !ownerId) return null

  async function handleSave({ saveEnrichedAccount }) {
    setSaveError('')
    try {
      const account = await saveEnrichedAccount()
      onSaved?.(account)
      onClose?.()
    } catch (err) {
      setSaveError(readableError(err))
      throw err
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
      <div className="max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded border border-border-glow/50 bg-bg-elev p-4 shadow-xl">
        <p className="text-sm font-semibold text-text-primary">Bankverbindung</p>
        <p className="mt-1 text-[10px] text-text-muted">
          IBAN eingeben — Bankname, BIC und BLZ werden automatisch recherchiert (DB + OpenIBAN).
        </p>
        <BankAccountEnrichmentForm
          ownerKind={ownerKind}
          ownerId={ownerId}
          initialValues={mergedInitial}
          saveError={saveError}
          saveLabel="Speichern"
          onSave={handleSave}
          onClose={onClose}
        />
      </div>
    </div>
  )
}
