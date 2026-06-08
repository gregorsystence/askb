import { useEffect, useMemo, useState } from 'react'
import { normalizeIban } from '../../lib/ibanUtils'
import { BankAccountEnrichmentForm, readableError } from '../banking/BankAccountEnrichmentForm'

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

function firstNonEmpty(...values) {
  for (const value of values) {
    const text = String(value || '').trim()
    if (text) return text
  }
  return ''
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

function buildSeedFieldSources(row, draft) {
  return {
    iban: draft.iban ? (row?.csv_reference?.counterparty_iban ? 'csv' : row?.counterparty_iban ? 'bb' : 'suggested') : '',
    bic: draft.bic ? (row?.csv_reference?.counterparty_bic ? 'csv' : row?.counterparty_bic ? 'bb' : 'suggested') : '',
    account_holder_name: draft.account_holder_name ? (row?.csv_reference?.account_holder_name ? 'csv' : 'bb') : '',
    bankname: draft.bankname ? 'suggested' : '',
    blz: draft.blz ? 'suggested' : '',
  }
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
 * Modal: Bank prüfen / anlegen — payment context with entity picker + link flow.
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
  const [saveError, setSaveError] = useState('')
  const [formState, setFormState] = useState({})

  const bankDraft = useMemo(
    () => buildBankDraftFromRow(row),
    [row?.counterparty_iban, row?.counterparty_bic, row?.counterparty_name, row?.account_holder_name, row?.csv_reference, row?.suggested_bank_account],
  )

  const seedFieldSources = useMemo(
    () => buildSeedFieldSources(row, bankDraft),
    [row, bankDraft],
  )

  const ownerKind = OWNER_KIND_MAP[entityKind] || entityKind
  const ownerId = entityId

  useEffect(() => {
    if (row?.id) requestEntityLists?.()
  }, [row?.id, requestEntityLists])

  useEffect(() => {
    setEntityKind(row?.entity_kind || '')
    setEntityId(row?.entity_id || '')
    setEntityLabelState(row?.entity_label || '')
    setInvoiceId(row?.invoice_id || '')
    setSaveError('')
    setFormState({})
  }, [row?.id, row?.entity_kind, row?.entity_id, row?.entity_label])

  const entityChoices = useMemo(
    () => getEntityChoices?.(entityKind, entityId, entityLabelState || row?.entity_label) || [],
    [getEntityChoices, entityKind, entityId, entityLabelState, row?.entity_label],
  )

  const entityLabel = useMemo(() => {
    const hit = entityChoices.find((o) => String(o.value) === String(entityId))
    return hit?.label || entityLabelState || row?.entity_label || ''
  }, [entityChoices, entityId, entityLabelState, row?.entity_label])

  const form = formState.form || bankDraft
  const matchingEntityAccount = formState.matchingEntityAccount || null
  const ibanCheck = formState.ibanCheck || null
  const ibanForCheck = formState.ibanForCheck || normalizeIban(bankDraft.iban)

  const existingGlobalAccountId = ibanCheck?.existing_account_id || row?.suggested_bank_account?.existing_account_id

  const canSave = Boolean(ownerKind && ownerId && String(form.iban || '').trim() && String(form.account_holder_name || '').trim())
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

  const handleSave = async ({ saveEnrichedAccount: saveAccount, matchingEntityAccount: matching }) => {
    setSaveError('')
    try {
      if (matching?.id) {
        await linkBankAccount(matching.id)
        return
      }
      await persistEntitySelection()
      const account = await saveAccount()
      if (account?.id) {
        await linkBankAccount(account.id)
      }
    } catch (err) {
      setSaveError(readableError(err))
      throw err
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

        <BankAccountEnrichmentForm
          ownerKind={ownerKind}
          ownerId={ownerId}
          initialValues={bankDraft}
          invoiceId={invoiceId}
          seedFieldSources={seedFieldSources}
          ibanStatus={ibanStatus}
          ibanDisplayFallback={row.counterparty_iban}
          existingGlobalAccountId={existingGlobalAccountId}
          busy={busy}
          saveError={saveError}
          saveLabel="Speichern & verknüpfen"
          canSave={canSave}
          onSave={handleSave}
          onClose={onClose}
          onLinkExisting={linkExisting}
          onFormStateChange={setFormState}
        />
      </div>
    </div>
  )
}
