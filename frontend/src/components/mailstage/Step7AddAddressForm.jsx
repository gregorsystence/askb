import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'

import { formsApi } from '../../lib/api'

const OWNER_KIND_LABELS = {
  subunternehmer: 'Subunternehmer',
  lieferant: 'Lieferant',
  kunde: 'Kunde',
  mandant: 'Mandant',
}

const FIELD_DEFS = [
  { key: 'street', label: 'Straße', required: true },
  { key: 'house_number', label: 'Hausnr.', required: false },
  { key: 'postal_code', label: 'PLZ', required: false },
  { key: 'city', label: 'Ort', required: true },
  { key: 'country', label: 'Land', required: false },
]

const SOURCE_LABELS = {
  invoice_sender: 'Rechnung',
}

const inputClass =
  'w-full rounded border border-border-glow/50 bg-bg-base/30 px-2 py-1 text-xs text-text-primary focus:border-accent-soft focus:outline-none'

/**
 * Dedicated, standalone Step-7 enrichment form: fill a matched entity's missing address.
 *
 * When the backend prefill contains document-suggested address fields (e.g. from an invoice
 * sender block), those fields are shown with a source badge and a checkbox that the user must
 * actively check before the value is included in the submit payload. Fields without a
 * document suggestion fall back to a free-text input.
 */
export default function Step7AddAddressForm({ row, enrichment }) {
  const qc = useQueryClient()
  const prefill = enrichment?.prefill || {}
  const ownerKind = String(prefill.owner_kind || row?.entity_kind || '').trim()
  const ownerId = String(prefill.owner_id || row?.prematch_entity_id || '').trim()
  const canResolve = Boolean(ownerKind && ownerId)
  const docSource = prefill._source || null

  // Which fields have a document-suggested value?
  const docSuggestions = {}
  for (const field of FIELD_DEFS) {
    const v = String(prefill[field.key] || '').trim()
    if (v && docSource) docSuggestions[field.key] = v
  }
  const hasDocSuggestions = Object.keys(docSuggestions).length > 0

  // Checkboxes: which suggested fields did the user accept?
  const [checked, setChecked] = useState(new Set())

  // Free-text values for fields without a document suggestion
  const initialValues = {}
  for (const field of FIELD_DEFS) {
    if (!docSuggestions[field.key]) {
      initialValues[field.key] = field.key === 'country' ? 'Deutschland' : ''
    }
  }
  const [values, setValues] = useState(initialValues)

  const [done, setDone] = useState(false)

  function toggleChecked(key) {
    setChecked((prev) => {
      const next = new Set(prev)
      if (next.has(key)) next.delete(key)
      else next.add(key)
      return next
    })
  }

  function buildPayload() {
    const payload = { owner_kind: ownerKind, owner_id: ownerId }
    for (const field of FIELD_DEFS) {
      if (docSuggestions[field.key]) {
        if (checked.has(field.key)) payload[field.key] = docSuggestions[field.key]
      } else {
        const v = String(values[field.key] || '').trim()
        if (v) payload[field.key] = v
      }
    }
    return payload
  }

  const submitMutation = useMutation({
    mutationFn: () =>
      formsApi.submit('add_address_data', {
        context: {
          scope: 'mail_stage',
          target_id: String(row?.id || ''),
          prematch_entity_id: ownerId,
          extra: {},
        },
        payload: buildPayload(),
      }),
    onSuccess: () => {
      setDone(true)
      qc.invalidateQueries({ queryKey: ['contractors'] })
      qc.invalidateQueries({ queryKey: ['suppliers'] })
      qc.invalidateQueries({ queryKey: ['customers'] })
    },
  })

  if (!canResolve) {
    return (
      <p className="text-warning">
        Kein Prematch-Entität gesetzt — Adresse kann nicht zugeordnet werden.
      </p>
    )
  }

  if (done) {
    return <p className="text-success">Adresse gespeichert.</p>
  }

  // Validation: street and city must be provided (either from checked suggestion or free text)
  const effectiveStreet = docSuggestions.street
    ? (checked.has('street') ? docSuggestions.street : '')
    : String(values.street || '').trim()
  const effectiveCity = docSuggestions.city
    ? (checked.has('city') ? docSuggestions.city : '')
    : String(values.city || '').trim()
  const canSubmit = Boolean(effectiveStreet && effectiveCity)

  return (
    <div className="w-full">
      <p className="text-[11px] text-text-muted">
        Adresse für {OWNER_KIND_LABELS[ownerKind] || ownerKind} ergänzen
      </p>

      {hasDocSuggestions && (
        <p className="mt-1 text-[10px] text-accent-soft">
          Aus Dokument ({SOURCE_LABELS[docSource] || docSource}): Felder zum Übernehmen auswählen
        </p>
      )}

      <div className="mt-2 grid gap-2 sm:grid-cols-2">
        {FIELD_DEFS.map((field) => {
          const suggestion = docSuggestions[field.key]
          if (suggestion) {
            const isChecked = checked.has(field.key)
            return (
              <label
                key={field.key}
                className="flex cursor-pointer flex-col gap-0.5"
                onClick={() => toggleChecked(field.key)}
              >
                <span className="flex items-center gap-1 text-[10px] uppercase tracking-[0.14em] text-text-muted">
                  {field.label}{field.required ? ' *' : ''}
                  <span className="rounded bg-accent-soft/20 px-1 py-0 text-[9px] text-accent-soft">
                    {SOURCE_LABELS[docSource] || docSource}
                  </span>
                </span>
                <div
                  className={[
                    'flex items-center gap-1.5 rounded border px-2 py-1',
                    isChecked
                      ? 'border-success/60 bg-success/10'
                      : 'border-border-glow/30 bg-bg-base/20 opacity-60',
                  ].join(' ')}
                >
                  <input
                    type="checkbox"
                    checked={isChecked}
                    onChange={() => toggleChecked(field.key)}
                    onClick={(e) => e.stopPropagation()}
                    className="h-3 w-3 accent-success"
                  />
                  <span className="text-xs text-text-primary">{suggestion}</span>
                </div>
              </label>
            )
          }
          return (
            <label key={field.key} className="flex flex-col gap-0.5">
              <span className="text-[10px] uppercase tracking-[0.14em] text-text-muted">
                {field.label}{field.required ? ' *' : ''}
              </span>
              <input
                className={inputClass}
                value={values[field.key] || ''}
                onChange={(e) =>
                  setValues((prev) => ({ ...prev, [field.key]: e.target.value }))
                }
              />
            </label>
          )
        })}
      </div>

      <div className="mt-2 flex items-center gap-2">
        <button
          type="button"
          className="rounded border border-success/60 px-2 py-1 text-[10px] uppercase tracking-[0.16em] text-success hover:bg-success/10 disabled:opacity-50"
          onClick={() => submitMutation.mutate()}
          disabled={!canSubmit || submitMutation.isPending}
          title={!canSubmit ? 'Straße und Ort sind erforderlich' : 'Adresse speichern'}
        >
          {submitMutation.isPending ? 'Speichert…' : 'Adresse speichern'}
        </button>
        {submitMutation.isError ? (
          <span className="text-[10px] text-danger">
            Fehler beim Speichern: {String(submitMutation.error?.message || 'unbekannt')}
          </span>
        ) : null}
      </div>
    </div>
  )
}
