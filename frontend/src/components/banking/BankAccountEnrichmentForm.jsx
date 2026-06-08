import { useQuery } from '@tanstack/react-query'
import { useEffect, useMemo, useState } from 'react'

import { accountFormModule } from '../../forms/account_form'
import { bankingAccountsApi } from '../../lib/api'
import { normalizeIban } from '../../lib/ibanUtils'
import { MatchTrafficLight } from '../mailstage/MatchTrafficLight'
import { readableError, sourceLabel } from './bankFormConstants'
import {
  applyPrefillToForm,
  mergeFieldSources,
  mergePrefillFieldSources,
  resolveEntityIbanStatus,
} from './bankFormUtils'
import { useBankAccountEnrichment } from './useBankAccountEnrichment'

function labelForField(key) {
  return accountFormModule.labelForField(key) || key
}

/**
 * Full bank enrichment form: IBAN research panel, source badges, entity hints, existing accounts.
 * Shared by entity modals (BankingAccountModal) and payment bank review.
 */
export function BankAccountEnrichmentForm({
  ownerKind,
  ownerId,
  initialValues = {},
  invoiceId = null,
  seedFieldSources = {},
  ibanStatus: ibanStatusOverride = null,
  ibanDisplayFallback = '',
  existingGlobalAccountId = null,
  busy = false,
  saveError: saveErrorProp = '',
  saveLabel = 'Speichern',
  canSave: canSaveOverride = null,
  onSave,
  onClose,
  onLinkExisting = null,
  onFormStateChange = null,
  showFooter = true,
  footerExtra = null,
}) {
  const [fieldSources, setFieldSources] = useState({})
  const [saveErrorLocal, setSaveErrorLocal] = useState('')
  const saveError = saveErrorProp || saveErrorLocal

  const enabled = Boolean(ownerKind && ownerId)

  const {
    form,
    setForm,
    updateField,
    bicNotice,
    setBicNotice,
    ibanForCheck,
    prefillQuery,
    bicLookupMutation,
    listQuery: banksQuery,
    createMutation,
    saveEnrichedAccount,
    canSave: bankCanSave,
    prefillComplete,
    formFields: FORM_FIELDS,
  } = useBankAccountEnrichment({
    ownerKind,
    ownerId,
    initialValues,
    enabled,
  })

  const ibanCheck = prefillQuery.data

  useEffect(() => {
    setFieldSources(seedFieldSources || {})
    setSaveErrorLocal('')
  }, [ownerKind, ownerId, seedFieldSources])

  const entityHintsQuery = useQuery({
    queryKey: ['entity-bank-hints', ownerKind, ownerId, invoiceId, ibanForCheck],
    queryFn: () => bankingAccountsApi.entityBankHints({
      entity_kind: ownerKind,
      entity_id: ownerId,
      invoice_id: invoiceId || undefined,
      iban: ibanForCheck || undefined,
    }),
    enabled,
    staleTime: 30_000,
  })

  useEffect(() => {
    if (!entityHintsQuery.data) return
    setForm((prev) => applyPrefillToForm(prev, entityHintsQuery.data))
    setFieldSources((prev) => mergeFieldSources(prev, entityHintsQuery.data.field_sources || []))
  }, [entityHintsQuery.data, setForm])

  useEffect(() => {
    if (!prefillQuery.data) return
    setFieldSources((prev) => mergePrefillFieldSources(prev, prefillQuery.data))
  }, [prefillQuery.data])

  const matchingEntityAccount = useMemo(() => {
    const iban = normalizeIban(form.iban)
    if (!iban || !(banksQuery.data || []).length) return null
    return (banksQuery.data || []).find((bank) => normalizeIban(bank.iban) === iban) || null
  }, [banksQuery.data, form.iban])

  useEffect(() => {
    onFormStateChange?.({
      form,
      matchingEntityAccount,
      ibanForCheck,
      ibanCheck,
    })
  }, [form, matchingEntityAccount, ibanForCheck, ibanCheck, onFormStateChange])

  const ibanStatus = ibanStatusOverride ?? resolveEntityIbanStatus({
    ibanForCheck,
    ibanCheck,
    existingGlobalAccountId,
    matchingEntityAccount,
  })

  const canSave = canSaveOverride ?? Boolean(enabled && bankCanSave)
  const displayIban = form.iban || ibanDisplayFallback || '—'

  async function handleSaveClick() {
    setSaveErrorLocal('')
    try {
      await onSave?.({ saveEnrichedAccount, matchingEntityAccount, form })
    } catch (err) {
      setSaveErrorLocal(readableError(err))
    }
  }

  return (
    <>
      <div className="mt-4 rounded border border-border-glow/40 bg-bg-base/20 p-3">
        <div className="flex items-center justify-between gap-2">
          <p className="text-[10px] uppercase tracking-wider text-text-muted">IBAN-Recherche</p>
          <MatchTrafficLight status={ibanStatus} />
        </div>
        <p className="mt-2 font-mono text-sm text-text-primary">{displayIban}</p>
        {prefillQuery.isFetching && (
          <p className="mt-1 text-xs text-text-muted">Bankdaten werden recherchiert…</p>
        )}
        {entityHintsQuery.isFetching && enabled && (
          <p className="mt-1 text-xs text-text-muted">Rechnungen der Entität werden durchsucht…</p>
        )}
        {(entityHintsQuery.data?.account_number || ibanCheck?.account_number) && (
          <p className="mt-1 text-xs text-text-muted">
            Kontonummer: {entityHintsQuery.data?.account_number || ibanCheck.account_number}
            {entityHintsQuery.data?.account_number && fieldSources.account_number !== 'iban_parse' ? ' (Rechnung)' : ''}
          </p>
        )}
        {entityHintsQuery.data?.invoice_sources?.length > 0 && (
          <p className="mt-1 text-xs text-emerald-200">
            Bankdaten aus Rechnung(en): {entityHintsQuery.data.invoice_sources.slice(0, 3).join(', ')}
          </p>
        )}
        {ibanCheck?.bank_city && (
          <p className="mt-1 text-xs text-text-muted">Bankstandort: {ibanCheck.bank_city}</p>
        )}
        {ibanCheck?.warnings?.length > 0 && (
          <p className="mt-1 text-xs text-amber-200">{ibanCheck.warnings.join(' · ')}</p>
        )}
        {prefillComplete && (
          <p className="mt-1 text-xs text-emerald-200">Auto-Ausfüllung komplett — prüfen und speichern.</p>
        )}
      </div>

      <div className="mt-4 grid gap-2 md:grid-cols-2">
        {FORM_FIELDS.map((key) => (
          <label key={key} className="flex flex-col gap-1 text-xs">
            <span className="flex items-center gap-2 text-[10px] uppercase tracking-wider text-text-muted">
              {labelForField(key)}
              {key === 'iban' ? ' *' : ''}
              {fieldSources[key] && (
                <span className="rounded bg-bg-base/60 px-1 py-0.5 text-[9px] normal-case text-emerald-200">
                  {sourceLabel(fieldSources[key])}
                </span>
              )}
            </span>
            <div className="flex gap-2">
              <input
                className="min-w-0 flex-1 rounded border border-border-glow/70 bg-bg-base px-2 py-1.5 text-sm font-mono text-text-primary focus:border-accent-soft focus:outline-none"
                value={form[key] || ''}
                disabled={busy}
                onChange={(e) => {
                  updateField(key, e.target.value)
                  if (key === 'bic') setBicNotice('')
                }}
              />
              {key === 'bic' && (
                <button
                  type="button"
                  className="shrink-0 rounded border border-accent-soft/60 px-2 py-1 text-[10px] uppercase"
                  disabled={busy || bicLookupMutation.isPending || String(form.bic || '').trim().length < 8}
                  onClick={() => bicLookupMutation.mutate(String(form.bic || '').trim().toUpperCase())}
                >
                  BIC
                </button>
              )}
            </div>
          </label>
        ))}
        {bicNotice && <p className="text-xs text-text-muted md:col-span-2">{bicNotice}</p>}
        <label className="flex items-center gap-2 text-xs md:col-span-2">
          <input
            type="checkbox"
            checked={form.is_active}
            disabled={busy}
            onChange={(e) => setForm((prev) => ({ ...prev, is_active: e.target.checked }))}
          />
          Konto aktiv
        </label>
      </div>

      {(banksQuery.data || []).length > 0 && (
        <div className="mt-4">
          <p className="text-[10px] uppercase tracking-wider text-text-muted">Bestehende Konten der Entität</p>
          <ul className="mt-2 space-y-1">
            {(banksQuery.data || []).map((bank) => (
              <li
                key={bank.id}
                className="flex items-center justify-between gap-2 rounded border border-border-glow/30 px-2 py-1.5 text-xs"
              >
                <span className="font-mono">{bank.iban || '—'}</span>
                <span className="truncate text-text-muted">{bank.bankname || bank.account_holder_name || '—'}</span>
                {onLinkExisting ? (
                  <button
                    type="button"
                    className="shrink-0 rounded border border-accent-soft/50 px-2 py-0.5 text-[10px] uppercase"
                    disabled={busy}
                    onClick={() => onLinkExisting(bank.id)}
                  >
                    Verknüpfen
                  </button>
                ) : null}
              </li>
            ))}
          </ul>
        </div>
      )}

      {showFooter ? (
        <div className="mt-5 flex flex-wrap justify-end gap-2">
          {saveError ? (
            <p className="mr-auto w-full text-xs text-danger">{saveError}</p>
          ) : null}
          {createMutation.isError && !saveError ? (
            <p className="mr-auto w-full text-xs text-danger">{readableError(createMutation.error)}</p>
          ) : null}
          {footerExtra}
          {onClose ? (
            <button
              type="button"
              className="rounded border border-border-glow/50 px-3 py-1.5 text-xs"
              onClick={onClose}
            >
              Abbrechen
            </button>
          ) : null}
          {onSave ? (
            <button
              type="button"
              className="rounded border border-accent-soft/60 px-3 py-1.5 text-xs uppercase tracking-wider disabled:opacity-40"
              disabled={!canSave || busy || createMutation.isPending || prefillQuery.isFetching}
              onClick={handleSaveClick}
            >
              {prefillComplete && saveLabel.includes('Speichern') ? `${saveLabel} (1 Klick)` : saveLabel}
            </button>
          ) : null}
        </div>
      ) : null}
    </>
  )
}

export { readableError } from './bankFormConstants'
