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

const inputClass =
  'w-full rounded border border-border-glow/50 bg-bg-base/30 px-2 py-1 text-xs text-text-primary focus:border-accent-soft focus:outline-none'

/**
 * Dedicated, standalone Step-7 enrichment form: fill a matched entity's missing address.
 * Modular (own file), lazy-rendered only when an add_address_data enrichment is present.
 * Submits via the modular forms API (entity_address_upsert handler); never blocks commit.
 */
export default function Step7AddAddressForm({ row, enrichment }) {
  const qc = useQueryClient()
  const prefill = enrichment?.prefill || {}
  const ownerKind = String(prefill.owner_kind || row?.entity_kind || '').trim()
  const ownerId = String(prefill.owner_id || row?.prematch_entity_id || '').trim()
  const canResolve = Boolean(ownerKind && ownerId)

  const [values, setValues] = useState({
    street: String(prefill.street || ''),
    house_number: String(prefill.house_number || ''),
    postal_code: String(prefill.postal_code || ''),
    city: String(prefill.city || ''),
    country: String(prefill.country || 'Deutschland'),
  })
  const [done, setDone] = useState(false)

  const submitMutation = useMutation({
    mutationFn: () =>
      formsApi.submit('add_address_data', {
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

  const streetMissing = !String(values.street || '').trim()
  const cityMissing = !String(values.city || '').trim()

  return (
    <div className="w-full">
      <p className="text-[11px] text-text-muted">
        Adresse für {OWNER_KIND_LABELS[ownerKind] || ownerKind} ergänzen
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
            />
          </label>
        ))}
      </div>
      <div className="mt-2 flex items-center gap-2">
        <button
          type="button"
          className="rounded border border-success/60 px-2 py-1 text-[10px] uppercase tracking-[0.16em] text-success hover:bg-success/10 disabled:opacity-50"
          onClick={() => submitMutation.mutate()}
          disabled={streetMissing || cityMissing || submitMutation.isPending}
          title={streetMissing || cityMissing ? 'Straße und Ort sind erforderlich' : 'Adresse speichern'}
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
