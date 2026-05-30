import { useQuery } from '@tanstack/react-query'
import { useEffect, useMemo, useState } from 'react'
import { accountFormModule } from '../../forms/account_form'
import { useBankAccountEnrichment } from '../banking/useBankAccountEnrichment'
import { bankingAccountsApi } from '../../lib/api'
import { normalizeIban } from '../../lib/ibanUtils'
import { MatchTrafficLight } from '../mailstage/MatchTrafficLight'

const OWNER_KIND_MAP = {
  subunternehmer: 'subunternehmer',
  lieferant: 'lieferant',
  kunde: 'kunde',
  mandant: 'mandant',
  finanzamt: 'finanzamt',
}

const ENTITY_KIND_OPTIONS = [
  { value: 'subunternehmer', label: 'Subunternehmer' },
  { value: 'lieferant', label: 'Lieferant' },
  { value: 'kunde', label: 'Kunde' },
  { value: 'mandant', label: 'Mandant' },
  { value: 'finanzamt', label: 'Finanzamt' },
  { value: 'other_contact', label: 'Sonstiger Kontakt' },
]

const SOURCE_LABELS = {
  iban_parse: 'IBAN',
  banking_accounts_db: 'DB',
  entity_banking_account: 'Entität-DB',
  invoice_text: 'Rechnung',
  openiban: 'OpenIBAN',
  blz_hint: 'BLZ-Katalog',
  bic_hint: 'BIC',
  bb: 'BB',
  csv: 'CSV',
  suggested: 'Matcher',
  hint: 'Vorschlag',
}

function labelForField(key) {
  return accountFormModule.labelForField(key) || key
}

function firstNonEmpty(...values) {
  for (const value of values) {
    const text = String(value || '').trim()
    if (text) return text
  }
  return ''
}

function readableError(err) {
  const detail = err?.response?.data?.detail
  if (typeof detail === 'string' && detail.trim()) return detail
  if (Array.isArray(detail)) return detail.map((row) => row?.msg || String(row)).join(' · ')
  return err?.message || 'Speichern fehlgeschlagen'
}

function buildBankDraftFromRow(row) {
  const suggested = row?.suggested_bank_account || {}
  const csv = row?.csv_reference || {}
  return {
    bankname: firstNonEmpty(suggested.bankname),
    blz: firstNonEmpty(suggested.blz),
    iban: firstNonEmpty(suggested.iban, row?.counterparty_iban, csv.counterparty_iban),
    bic: firstNonEmpty(suggested.bic, row?.counterparty_bic, csv.counterparty_bic),
    account_holder_name: firstNonEmpty(
      row?.account_holder_name,
      suggested.account_holder_name,
      csv.account_holder_name,
      row?.counterparty_name,
    ),
    existing_account_id: suggested.existing_account_id || null,
  }
}

function applyPrefillToForm(prev, prefill, locked = {}) {
  const next = { ...prev }
  for (const key of ['bankname', 'blz', 'iban', 'bic']) {
    if (locked[key]) continue
    const candidate = key === 'iban'
      ? normalizeIban(prefill?.[key] || prefill?.iban)
      : prefill?.[key]
    if (candidate && !next[key]) next[key] = candidate
  }
  if (!locked.account_holder_name && !next.account_holder_name && prefill?.account_holder_name_hint) {
    next.account_holder_name = prefill.account_holder_name_hint
  }
  return next
}

export function resolveIbanMatchStatus(row) {
  const status = row?.bank_account_display?.status
  if (row?.bank_account_id || status === 'linked') return 'match'
  if (status === 'recorded' || status === 'entity_recorded') return 'pending'
  const iban = normalizeIban(row?.counterparty_iban)
  if (!iban) return 'no_match'
  if (row?.suggested_bank_account?.iban || row?.suggested_bank_account?.existing_account_id) return 'pending'
  if (row?.bank_account_status === 'suggested' || row?.bank_account_status === 'recorded') return 'pending'
  return 'pending'
}

/**
 * Modal: Bank prüfen / anlegen — IBAN/BIC-Recherche, Auto-Ausfüllen aus BB/CSV/DB/OpenIBAN.
 */
export function PaymentBankReviewModal({
  row,
  getEntityChoices,
  requestEntityLists,
  invoiceOptions = [],
  onClose,
  onPatch,
  onLinkBank,
  busy = false,
}) {
  const [entityKind, setEntityKind] = useState(row?.entity_kind || '')
  const [entityId, setEntityId] = useState(row?.entity_id || '')
  const [entityLabelState, setEntityLabelState] = useState(row?.entity_label || '')
  const [invoiceId, setInvoiceId] = useState(row?.invoice_id || '')
  const [fieldSources, setFieldSources] = useState({})
  const [saveError, setSaveError] = useState('')

  const bankDraft = useMemo(
    () => buildBankDraftFromRow(row),
    [row?.counterparty_iban, row?.counterparty_bic, row?.counterparty_name, row?.account_holder_name, row?.csv_reference, row?.suggested_bank_account],
  )

  const ownerKind = OWNER_KIND_MAP[entityKind] || entityKind
  const ownerId = entityId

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
    initialValues: bankDraft,
    enabled: Boolean(row),
  })

  const ibanCheck = prefillQuery.data

  useEffect(() => {
    if (row?.id) requestEntityLists?.()
  }, [row?.id, requestEntityLists])

  useEffect(() => {
    const draft = buildBankDraftFromRow(row)
    setEntityKind(row?.entity_kind || '')
    setEntityId(row?.entity_id || '')
    setEntityLabelState(row?.entity_label || '')
    setInvoiceId(row?.invoice_id || '')
    setFieldSources({
      iban: draft.iban ? (row?.csv_reference?.counterparty_iban ? 'csv' : row?.counterparty_iban ? 'bb' : 'suggested') : '',
      bic: draft.bic ? (row?.csv_reference?.counterparty_bic ? 'csv' : row?.counterparty_bic ? 'bb' : 'suggested') : '',
      account_holder_name: draft.account_holder_name ? (row?.csv_reference?.account_holder_name ? 'csv' : 'bb') : '',
      bankname: draft.bankname ? 'suggested' : '',
      blz: draft.blz ? 'suggested' : '',
    })
    setBicNotice('')
  }, [row?.id, row?.entity_kind, row?.entity_id, row?.entity_label, row?.counterparty_iban, row?.counterparty_bic, row?.counterparty_name, row?.csv_reference, row?.suggested_bank_account, setBicNotice])

  const entityHintsQuery = useQuery({
    queryKey: ['entity-bank-hints', entityKind, entityId, invoiceId, ibanForCheck],
    queryFn: () => bankingAccountsApi.entityBankHints({
      entity_kind: entityKind,
      entity_id: entityId,
      invoice_id: invoiceId || undefined,
      iban: ibanForCheck || undefined,
    }),
    enabled: Boolean(entityKind && entityId),
    staleTime: 30_000,
  })

  useEffect(() => {
    if (!entityHintsQuery.data) return
    setForm((prev) => applyPrefillToForm(prev, entityHintsQuery.data))
    setFieldSources((prev) => {
      const next = { ...prev }
      for (const entry of entityHintsQuery.data.field_sources || []) {
        const [key, source] = String(entry).split(':')
        if (key && source && !next[key]) next[key] = source
      }
      return next
    })
  }, [entityHintsQuery.data, setForm])

  useEffect(() => {
    if (!prefillQuery.data) return
    setFieldSources((prev) => {
      const next = { ...prev }
      for (const entry of prefillQuery.data.field_sources || []) {
        const [key, source] = String(entry).split(':')
        if (key && source && !next[key]) next[key] = source
      }
      if (prefillQuery.data.bankname && !next.bankname) next.bankname = 'openiban'
      if (prefillQuery.data.bic && !next.bic) next.bic = 'openiban'
      if (prefillQuery.data.blz && !next.blz) next.blz = 'openiban'
      return next
    })
  }, [prefillQuery.data])

  const entityChoices = useMemo(
    () => getEntityChoices?.(entityKind, entityId, entityLabelState || row?.entity_label) || [],
    [getEntityChoices, entityKind, entityId, entityLabelState, row?.entity_label],
  )

  const entityLabel = useMemo(() => {
    const hit = entityChoices.find((o) => String(o.value) === String(entityId))
    return hit?.label || entityLabelState || row?.entity_label || ''
  }, [entityChoices, entityId, entityLabelState, row?.entity_label])

  const existingGlobalAccountId = ibanCheck?.existing_account_id || row?.suggested_bank_account?.existing_account_id

  const matchingEntityAccount = useMemo(() => {
    const iban = normalizeIban(form.iban)
    if (!iban || !(banksQuery.data || []).length) return null
    return (banksQuery.data || []).find((bank) => normalizeIban(bank.iban) === iban) || null
  }, [banksQuery.data, form.iban])

  const canSave = Boolean(ownerKind && ownerId && bankCanSave)
  const ibanStatus = row?.bank_account_id || matchingEntityAccount
    ? 'match'
    : ibanCheck?.matched_in_db || existingGlobalAccountId
      ? 'match'
      : ibanCheck?.valid === false
        ? 'no_match'
        : ibanForCheck
          ? 'pending'
          : 'no_match'

  const persistEntitySelection = async () => {
    if (!entityKind || !entityId) {
      throw new Error('Bitte Entitätstyp und Entität wählen.')
    }
    if (!onPatch) return
    await onPatch(row.id, {
      entity_kind: entityKind,
      entity_id: entityId,
      invoice_id: invoiceId || null,
    })
  }

  const linkBankAccount = async (bankId) => {
    await persistEntitySelection()
    if (onLinkBank) {
      await onLinkBank(bankId, {
        account_holder_name: form.account_holder_name?.trim() || null,
      })
    }
    onClose?.()
  }

  const linkExisting = async (bankId) => {
    setSaveError('')
    try {
      await linkBankAccount(bankId)
    } catch (err) {
      setSaveError(readableError(err))
    }
  }

  const handleSave = async () => {
    setSaveError('')
    try {
      if (matchingEntityAccount?.id) {
        await linkBankAccount(matchingEntityAccount.id)
        return
      }
      await persistEntitySelection()
      const account = await saveEnrichedAccount()
      if (account?.id) {
        await linkBankAccount(account.id)
      }
    } catch (err) {
      setSaveError(readableError(err))
    }
  }

  if (!row) return null

  return (
    <div className="fixed inset-0 z-[60] flex items-center justify-center bg-black/55 p-4" onClick={onClose}>
      <div
        className="max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded border border-border-glow/50 bg-bg-elev p-4 shadow-xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-3">
          <div>
            <p className="text-sm font-semibold text-text-primary">Bank prüfen / anlegen</p>
            <p className="mt-0.5 text-xs text-text-muted">
              {row.counterparty_name || '—'} · {row.booking_date || '—'} · {row.amount != null ? `${row.amount} €` : '—'}
            </p>
            {row.purpose && (
              <p className="mt-1 text-[10px] text-text-faint" title={row.purpose}>
                {String(row.purpose).length > 120 ? `${String(row.purpose).slice(0, 120)}…` : row.purpose}
              </p>
            )}
            {row.csv_reference && (
              <p className="mt-1 text-[10px] text-emerald-200">
                CSV: {row.csv_reference.source_filename}
                {row.csv_reference.counterparty_iban ? ` · IBAN ${row.csv_reference.counterparty_iban}` : ''}
                {row.csv_reference.counterparty_bic ? ` · BIC ${row.csv_reference.counterparty_bic}` : ''}
              </p>
            )}
          </div>
          <button type="button" className="text-xs text-text-muted" onClick={onClose}>✕</button>
        </div>

        {(matchingEntityAccount || existingGlobalAccountId) && (
          <div className="mt-3 rounded border border-emerald-400/40 bg-emerald-400/10 p-3">
            <p className="text-xs text-emerald-100">Bestehendes Konto erkannt — direkt verknüpfen ohne Neuanlage.</p>
            <div className="mt-2 flex flex-wrap gap-2">
              {matchingEntityAccount && (
                <button
                  type="button"
                  className="rounded border border-emerald-300/60 px-3 py-1 text-[11px] uppercase"
                  disabled={busy}
                  onClick={() => linkExisting(matchingEntityAccount.id)}
                >
                  Entitäts-Konto verknüpfen
                </button>
              )}
              {existingGlobalAccountId && String(existingGlobalAccountId) !== String(matchingEntityAccount?.id || '') && (
                <button
                  type="button"
                  className="rounded border border-emerald-300/60 px-3 py-1 text-[11px] uppercase"
                  disabled={busy}
                  onClick={() => linkExisting(existingGlobalAccountId)}
                >
                  DB-Konto verknüpfen
                </button>
              )}
            </div>
          </div>
        )}

        <div className="mt-4 grid gap-3 md:grid-cols-2">
          <label className="flex flex-col gap-1 text-xs">
            <span className="text-[10px] uppercase tracking-wider text-text-muted">Entitätstyp</span>
            <select
              className="rounded border border-border-glow/70 bg-bg-base px-2 py-1.5 text-sm"
              value={entityKind}
              disabled={busy}
              onFocus={requestEntityLists}
              onChange={(e) => {
                setEntityKind(e.target.value)
                setEntityId('')
                setEntityLabelState('')
              }}
            >
              <option value="">— wählen —</option>
              {ENTITY_KIND_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>{opt.label}</option>
              ))}
            </select>
          </label>
          <label className="flex flex-col gap-1 text-xs">
            <span className="text-[10px] uppercase tracking-wider text-text-muted">Entität</span>
            <select
              className="rounded border border-border-glow/70 bg-bg-base px-2 py-1.5 text-sm"
              value={entityId}
              disabled={busy || !entityKind}
              onFocus={requestEntityLists}
              onChange={(e) => {
                const nextId = e.target.value
                setEntityId(nextId)
                const hit = entityChoices.find((o) => String(o.value) === String(nextId))
                setEntityLabelState(hit?.label || '')
              }}
            >
              <option value="">— wählen —</option>
              {entityChoices.map((opt) => (
                <option key={opt.value} value={opt.value}>{opt.label}</option>
              ))}
            </select>
          </label>
          {invoiceOptions.length > 0 && (
            <label className="flex flex-col gap-1 text-xs md:col-span-2">
              <span className="text-[10px] uppercase tracking-wider text-text-muted">Rechnungsreferenz</span>
              <select
                className="rounded border border-border-glow/70 bg-bg-base px-2 py-1.5 text-sm"
                value={invoiceId || ''}
                disabled={busy}
                onChange={(e) => setInvoiceId(e.target.value || null)}
              >
                <option value="">— keine Rechnung —</option>
                {invoiceOptions.map((opt) => (
                  <option key={opt.value} value={opt.value}>{opt.label}</option>
                ))}
              </select>
            </label>
          )}
        </div>

        <div className="mt-4 grid gap-2 rounded border border-border-glow/30 bg-bg-base/15 p-3 text-xs md:grid-cols-3">
          <div>
            <p className="text-[10px] uppercase tracking-wider text-text-muted">Gegenseite (BB)</p>
            <p className="mt-1 text-text-primary">{row.counterparty_name || '—'}</p>
          </div>
          <div>
            <p className="text-[10px] uppercase tracking-wider text-text-muted">Kontoinhaber</p>
            <p className="mt-1 text-text-primary">{row.account_holder_name || form.account_holder_name || row.counterparty_name || '—'}</p>
          </div>
          <div>
            <p className="text-[10px] uppercase tracking-wider text-text-muted">Entität (Match)</p>
            <p className="mt-1 text-text-primary">{entityLabel || '—'}</p>
          </div>
        </div>

        <div className="mt-4 rounded border border-border-glow/40 bg-bg-base/20 p-3">
          <div className="flex items-center justify-between gap-2">
            <p className="text-[10px] uppercase tracking-wider text-text-muted">IBAN-Recherche</p>
            <MatchTrafficLight status={ibanStatus} />
          </div>
          <p className="mt-2 font-mono text-sm text-text-primary">{form.iban || row.counterparty_iban || '—'}</p>
          {prefillQuery.isFetching && <p className="mt-1 text-xs text-text-muted">Bankdaten werden recherchiert…</p>}
          {entityHintsQuery.isFetching && entityKind && entityId && (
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
                {fieldSources[key] && (
                  <span className="rounded bg-bg-base/60 px-1 py-0.5 text-[9px] normal-case text-emerald-200">
                    {SOURCE_LABELS[fieldSources[key]] || fieldSources[key]}
                  </span>
                )}
              </span>
              <div className="flex gap-2">
                <input
                  className="min-w-0 flex-1 rounded border border-border-glow/70 bg-bg-base px-2 py-1.5 text-sm font-mono"
                  value={form[key] || ''}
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
                <li key={bank.id} className="flex items-center justify-between gap-2 rounded border border-border-glow/30 px-2 py-1.5 text-xs">
                  <span className="font-mono">{bank.iban || '—'}</span>
                  <span className="truncate text-text-muted">{bank.bankname || bank.account_holder_name || '—'}</span>
                  <button
                    type="button"
                    className="shrink-0 rounded border border-accent-soft/50 px-2 py-0.5 text-[10px] uppercase"
                    disabled={busy}
                    onClick={() => linkExisting(bank.id)}
                  >
                    Verknüpfen
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}

        <div className="mt-5 flex flex-wrap justify-end gap-2">
          {saveError && (
            <p className="mr-auto w-full text-xs text-danger">{saveError}</p>
          )}
          <button type="button" className="rounded border border-border-glow/50 px-3 py-1.5 text-xs" onClick={onClose}>
            Abbrechen
          </button>
          <button
            type="button"
            className="rounded border border-accent-soft/60 px-3 py-1.5 text-xs uppercase tracking-wider disabled:opacity-40"
            disabled={!canSave || busy || createMutation.isPending}
            onClick={handleSave}
          >
            {prefillComplete ? 'Speichern & verknüpfen (1 Klick)' : 'Speichern & verknüpfen'}
          </button>
        </div>
      </div>
    </div>
  )
}
