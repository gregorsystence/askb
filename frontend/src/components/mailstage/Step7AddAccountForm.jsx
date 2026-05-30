import { useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { bankingAccountsApi, formsApi } from '../../lib/api'
import { useBankAccountEnrichment } from '../banking/useBankAccountEnrichment'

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
 * Reuses the shared IBAN bank-account checker (useBankAccountEnrichment): the entered/suggested
 * IBAN live-resolves bankname/BIC/BLZ (DB + OpenIBAN), plus an explicit BIC lookup. The entity
 * bank hints (from invoices + banking_accounts) seed the initial values. Never blocks the commit;
 * submission goes through the modular forms API (add_account_data -> banking_account_upsert).
 */
export default function Step7AddAccountForm({ row, enrichment }) {
  const qc = useQueryClient()
  const prefill = enrichment?.prefill || {}
  const ownerKind = String(prefill.owner_kind || row?.entity_kind || '').trim()
  const ownerId = String(prefill.owner_id || row?.prematch_entity_id || '').trim()
  const canResolve = Boolean(ownerKind && ownerId)
  const [done, setDone] = useState(false)

  const hintsQuery = useQuery({
    queryKey: ['entity-bank-hints', ownerKind, ownerId],
    queryFn: () => bankingAccountsApi.entityBankHints({ entity_kind: ownerKind, entity_id: ownerId }),
    enabled: canResolve,
    staleTime: 60000,
  })

  const initialValues = useMemo(
    () => ({
      bankname: hintsQuery.data?.bankname || '',
      blz: hintsQuery.data?.blz || '',
      iban: hintsQuery.data?.iban || '',
      bic: hintsQuery.data?.bic || '',
      account_holder_name: hintsQuery.data?.account_holder_name_hint || row?.prematch_label || '',
    }),
    [hintsQuery.data, row?.prematch_label],
  )

  const {
    form,
    updateField,
    fieldSources,
    bicNotice,
    prefillQuery,
    bicLookupMutation,
  } = useBankAccountEnrichment({ ownerKind, ownerId, initialValues, enabled: canResolve })

  const submitMutation = useMutation({
    mutationFn: () =>
      formsApi.submit('add_account_data', {
        context: {
          scope: 'mail_stage',
          target_id: String(row?.id || ''),
          prematch_entity_id: ownerId,
          extra: {},
        },
        payload: {
          owner_kind: ownerKind,
          owner_id: ownerId,
          iban: form.iban || '',
          bic: form.bic || '',
          bankname: form.bankname || '',
          blz: form.blz || '',
          account_holder_name: form.account_holder_name || '',
        },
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

  const ibanMissing = !String(form.iban || '').trim()
  const invoiceSources = Array.isArray(hintsQuery.data?.invoice_sources) ? hintsQuery.data.invoice_sources : []
  const bicLen = String(form.bic || '').trim().length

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
              {fieldSources[field.key] ? (
                <span className="ml-1 text-[9px] text-accent-soft/80">({fieldSources[field.key]})</span>
              ) : null}
            </span>
            <input
              className={inputClass}
              value={form[field.key] || ''}
              onChange={(e) => updateField(field.key, e.target.value)}
              placeholder={hintsQuery.isLoading ? 'Lädt Vorschlag…' : ''}
            />
          </label>
        ))}
      </div>
      {prefillQuery.isFetching && (
        <p className="mt-1 text-[10px] text-text-muted">Bankdaten werden recherchiert…</p>
      )}
      {bicNotice ? <p className="mt-1 text-[10px] text-text-muted">{bicNotice}</p> : null}
      <div className="mt-2 flex items-center gap-2">
        <button
          type="button"
          className="rounded border border-accent-soft/60 px-2 py-1 text-[10px] uppercase tracking-[0.16em] text-accent-soft hover:bg-accent-soft/10 disabled:opacity-50"
          onClick={() => bicLookupMutation.mutate(String(form.bic || '').trim().toUpperCase())}
          disabled={bicLen < 8 || bicLookupMutation.isPending}
          title={bicLen < 8 ? 'BIC eingeben (min. 8 Zeichen)' : 'Bank aus BIC auflösen'}
        >
          {bicLookupMutation.isPending ? 'BIC…' : 'BIC auflösen'}
        </button>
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
