import { useMemo, useState } from 'react'
import { formsApi } from '../../lib/api'
import { getFormModule } from '../../forms/registry'

function buildInitialValues(formDef, prefill = {}) {
  const values = { ...prefill }
  for (const key of formDef?.fieldOrder || []) {
    if (values[key] === undefined || values[key] === null) {
      values[key] = ''
    }
  }
  return values
}

function EnrichmentFormBlock({ formEntry, rowId, onApplied, onPatchRow }) {
  const formCode = String(formEntry?.form_code || '').trim()
  const formDef = getFormModule(formCode)
  const [values, setValues] = useState(() => buildInitialValues(formDef, formEntry?.prefill || {}))
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [done, setDone] = useState(false)

  const visibleFields = useMemo(() => {
    if (!formDef) return []
    return formDef.fieldOrder.filter((key) => {
      if (formCode === 'add_contact_data' && (key === 'contact_type' || key === 'contact_id' || key === 'tax_id')) {
        return false
      }
      return true
    })
  }, [formCode, formDef])

  if (!formDef) {
    return (
      <p className="text-[10px] text-text-muted">
        Formular {formCode || '—'} nicht registriert
      </p>
    )
  }

  async function applySuggestion() {
    const suggestion = formEntry?.suggestion
    if (!suggestion?.entity_id || !onPatchRow) return
    await onPatchRow(rowId, {
      entity_kind: suggestion.entity_kind,
      prematch_entity_id: suggestion.entity_id,
      prematch_label: suggestion.label || null,
      matching_status: 'matched',
      matching_reasons: {
        commit_eligible: true,
        matchtype: suggestion.matchtype || 'manual',
        identity_conflict: false,
        contact_create_suggested: false,
      },
    })
    setDone(true)
  }

  async function submitForm() {
    setBusy(true)
    setError('')
    try {
      const result = await formsApi.submit(formCode, {
        context: {
          scope: 'mail_stage',
          target_id: rowId,
          extra: { prefill: formEntry?.prefill || {} },
        },
        payload: values,
      })
      const step = (result?.steps || []).find((s) => s.status === 'ok') || result?.steps?.[0]
      if (step?.entity_id && onPatchRow) {
        const entityKind = step.entity_kind || values.entity_kind || values.owner_kind
        const patch = {
          entity_kind: entityKind,
          prematch_entity_id: step.entity_id,
          prematch_label: values.company_name || values.lastname || values.contact_lastname || null,
          matching_status: 'matched',
          matching_reasons: {
            commit_eligible: true,
            matchtype: entityKind === 'other_contact' ? 'other_contact' : 'manual',
            prematch_contact_id: step.contact_id || null,
            identity_conflict: false,
            contact_create_suggested: false,
          },
        }
        await onPatchRow(rowId, patch)
      }
      setDone(true)
      onApplied?.(result)
    } catch (err) {
      const detail = err?.response?.data?.detail
      setError(typeof detail === 'string' ? detail : err?.message || 'Speichern fehlgeschlagen')
    } finally {
      setBusy(false)
    }
  }

  if (done) {
    return <p className="text-[10px] text-success">Stammdaten übernommen.</p>
  }

  return (
    <div className="mt-2 space-y-2 rounded border border-border-glow/30 bg-bg-base/20 p-2">
      <p className="text-[10px] font-medium text-text-primary">{formCode}</p>
      {visibleFields.map((key) => (
        <label key={key} className="block text-[10px] text-text-muted">
          {formDef.labelForField(key)}
          {key === 'entity_kind' ? (
            <select
              className="mt-0.5 w-full rounded border border-border-glow/40 bg-bg-base px-2 py-1 text-xs text-text-primary"
              value={values[key] || ''}
              onChange={(e) => setValues((prev) => ({ ...prev, [key]: e.target.value }))}
            >
              <option value="">— wählen —</option>
              <option value="kunde">Kunde</option>
              <option value="lieferant">Lieferant</option>
              <option value="subunternehmer">Subunternehmer</option>
              <option value="other">Sonstige (Matching-Hülle)</option>
            </select>
          ) : (
            <input
              className="mt-0.5 w-full rounded border border-border-glow/40 bg-bg-base px-2 py-1 text-xs text-text-primary"
              value={values[key] || ''}
              onChange={(e) => setValues((prev) => ({ ...prev, [key]: e.target.value }))}
            />
          )}
        </label>
      ))}
      {formEntry?.suggestion ? (
        <button
          type="button"
          className="rounded border border-primary/50 px-2 py-1 text-[10px] text-primary hover:bg-primary/10"
          onClick={applySuggestion}
        >
          Vorschlag übernehmen: {formEntry.suggestion.label}
        </button>
      ) : null}
      <button
        type="button"
        disabled={busy}
        className="rounded border border-success/60 px-2 py-1 text-[10px] text-success hover:bg-success/10 disabled:opacity-50"
        onClick={submitForm}
      >
        {busy ? 'Speichern …' : 'Anlegen & übernehmen'}
      </button>
      {error ? <p className="text-[10px] text-danger">{error}</p> : null}
    </div>
  )
}

/** Inline enrichment forms for identity fallback / conflict suggestions. */
export function MailIdentityEnrichmentPanel({ row, onPatchRow }) {
  const preview = row?.mail_matching_preview || {}
  const reasons = row?.matching_reasons || {}
  const forms = [
    ...(Array.isArray(preview.enrichment_forms) ? preview.enrichment_forms : []),
    ...(Array.isArray(reasons.enrichment_forms) ? reasons.enrichment_forms : []),
  ]
  const conflictSuggestion = reasons.identity_conflict_suggestion
  const deduped = []
  const seen = new Set()
  for (const form of forms) {
    const key = `${form.form_code}:${JSON.stringify(form.prefill || {})}`
    if (seen.has(key)) continue
    seen.add(key)
    deduped.push(form)
  }
  if (conflictSuggestion && !deduped.length) {
    deduped.push({
      form_code: 'add_contact_data',
      prefill: {
        owner_kind: conflictSuggestion.entity_kind,
        owner_id: conflictSuggestion.entity_id,
        email: row?.sender_email || '',
      },
      suggestion: conflictSuggestion,
    })
  }
  if (!deduped.length && !preview.contact_create_suggested && !reasons.contact_create_suggested) {
    return null
  }

  return (
    <div className="mt-2 rounded border border-amber-500/30 bg-amber-500/5 p-2">
      <p className="text-[10px] uppercase tracking-[0.14em] text-amber-200">Daten prüfen / anlegen</p>
      {preview.matchtype || reasons.matchtype ? (
        <p className="mt-1 text-[10px] text-text-muted">
          Matchtyp: {preview.matchtype || reasons.matchtype}
        </p>
      ) : null}
      {(preview.contact_create_suggested || reasons.contact_create_suggested) && !deduped.length ? (
        <p className="mt-1 text-[10px] text-amber-300">Kontakt anlegen vorgeschlagen — Felder manuell setzen oder Formular unten nutzen.</p>
      ) : null}
      {deduped.map((form, idx) => (
        <EnrichmentFormBlock
          key={`${form.form_code}-${idx}`}
          formEntry={form}
          rowId={row.id}
          onPatchRow={onPatchRow}
        />
      ))}
    </div>
  )
}
