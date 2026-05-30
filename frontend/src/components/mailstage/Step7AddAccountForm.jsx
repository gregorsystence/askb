import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { bankingAccountsApi, formsApi } from '../../lib/api'

const OWNER_KIND_LABELS = {
  subunternehmer: 'Subunternehmer',
  lieferant: 'Lieferant',
  kunde: 'Kunde',
  mandant: 'Mandant',
}

const FIELD_DEFS = [
  { key: 'iban', label: 'IBAN', required: true },
  { key: 'bic', label: 'BIC', required: false },
  { key: 'bankname', label: 'Bankname', required: false },
  { key: 'blz', label: 'BLZ', required: false },
  { key: 'account_holder_name', label: 'Kontoinhaber', required: false },
]

const inputClass =
  'w-full rounded border border-border-glow/50 bg-bg-base/30 px-2 py-1 text-xs text-text-primary focus:border-accent-soft focus:outline-none'

/**
 * Dedicated, standalone Step-7 enrichment form: add a bank account for the matched entity.
 * Modular (own file), lazy-rendered only when an add_account_data enrichment is present.
 * Prefills IBAN/BIC/bank from the invoice + entity bank hints. Never blocks the commit;
 * the user submits it explicitly via the modular forms API.
 */
export default function Step7AddAccountForm({ row, enrichment }) {
  const qc = useQueryClient()
  const prefill = enrichment?.prefill || {}
  const ownerKind = String(prefill.owner_kind || row?.entity_kind || '').trim()
  const ownerId = String(prefill.owner_id || row?.prematch_entity_id || '').trim()
  const canResolve = Boolean(ownerKind && ownerId)

  const [values, setValues] = useState({
    iban: '',
    bic: '',
    bankname: '',
    blz: '',
    account_holder_name: '',
  })
  const [done, setDone] = useState(false)

  const hintsQuery = useQuery({
    queryKey: ['entity-bank-hints', ownerKind, ownerId],
    queryFn: () => bankingAccountsApi.entityBankHints({ entity_kind: ownerKind, entity_id: ownerId }),
    enabled: canResolve,
    staleTime: 60000,
  })

  useEffect(() => {
    const h = hintsQuery.data
    if (!h) return
    setValues((prev) => ({
      iban: prev.iban || h.iban || '',
      bic: prev.bic || h.bic || '',
      bankname: prev.bankname || h.bankname || '',
      blz: prev.blz || h.blz || '',
      account_holder_name: prev.account_holder_name || row?.prematch_label || '',
    }))
  }, [hintsQuery.data, row?.prematch_label])

  const submitMutation = useMutation({
    mutationFn: () =>
      formsApi.submit('add_account_data', {
        context: {
          scope: 'mail_stage',
          target_id: String(row?.id || ''),
          prematch_entity_id: ownerId,
          extra: {},
        },
        payload: { owner_kind: ownerKind, owner_id: ownerId, ...values },
      }),
    onSuccess: () => {
      setDone(true)
      qc.invalidateQueries({ queryKey: ['banking-accounts'] })
      qc.invalidateQueries({ queryKey: ['entity-bank-hints', ownerKind, ownerId] })
    },
  })

  if (!canResolve) {
    return (
      <p className="text-warning">
        Kein Prematch-Entität gesetzt — Bankkonto kann nicht zugeordnet werden.
      </p>
    )
  }

  if (done) {
    return <p className="text-success">Bankkonto gespeichert.</p>
  }

  const ibanMissing = !String(values.iban || '').trim()
  const hintsLoaded = hintsQuery.isSuccess
  const invoiceSources = Array.isArray(hintsQuery.data?.invoice_sources) ? hintsQuery.data.invoice_sources : []

  return (
    <div className="w-full">
      <p className="text-[11px] text-text-muted">
        Bankkonto für {OWNER_KIND_LABELS[ownerKind] || ownerKind} ergänzen
        {invoiceSources.length ? ` · Vorschlag aus Rechnung ${invoiceSources[0]}` : ''}
      </p>
      <div className="mt-2 grid gap-2 sm:grid-cols-2">
        {FIELD_DEFS.map((field) => (
          <label key={field.key} className="flex flex-col gap-0.5">
            <span className="text-[10px] uppercase tracking-[0.14em] text-text-muted">
              {field.label}{field.required ? ' *' : ''}
            </span>
            <input
              className={inputClass}
              value={values[field.key] || ''}
              onChange={(e) => setValues((prev) => ({ ...prev, [field.key]: e.target.value }))}
              placeholder={hintsLoaded ? '' : 'Lädt Vorschlag…'}
            />
          </label>
        ))}
      </div>
      <div className="mt-2 flex items-center gap-2">
        <button
          type="button"
          className="rounded border border-success/60 px-2 py-1 text-[10px] uppercase tracking-[0.16em] text-success hover:bg-success/10 disabled:opacity-50"
          onClick={() => submitMutation.mutate()}
          disabled={ibanMissing || submitMutation.isPending}
          title={ibanMissing ? 'IBAN ist erforderlich' : 'Bankkonto speichern'}
        >
          {submitMutation.isPending ? 'Speichert…' : 'Bankkonto speichern'}
        </button>
        {submitMutation.isError ? (
          <span className="text-[10px] text-danger">
            Fehler beim Speichern: {String(submitMutation.error?.response?.data?.detail?.errors?.iban || submitMutation.error?.message || 'unbekannt')}
          </span>
        ) : null}
      </div>
    </div>
  )
}
