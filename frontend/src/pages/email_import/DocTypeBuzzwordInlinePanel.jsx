import { useMemo, useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { buzzwordsApi } from '../../lib/api'

const SCHEIN_CODES = new Set([
  'a1',
  'first_aid_certificate',
  'trade_registration',
  'forklift_license',
  'lift_platform_license',
  'welder_pass',
  'insurance',
  'tax_certificate',
  'other_proof',
  'su_scheine',
  'subcontractor_timesheet',
  'customer_timesheet',
])

function extractSubjectBuzzword(subject = '') {
  const tokens = String(subject || '')
    .toLowerCase()
    .replace(/[^a-zäöüß0-9\s-]/g, ' ')
    .split(/\s+/)
    .filter((t) => t.length >= 5)
  return tokens.find((t) => /stunden|schein|pass|nachweis|bescheinig|versicher|steuer|a1|stapler|hebeb|schwei/i.test(t)) || ''
}

/**
 * Inline panel inside attachment document block: suggest buzzword + doc type mapping.
 */
export function DocTypeBuzzwordInlinePanel({
  row,
  attachment,
  docClassificationOptions = [],
  docClassificationValue = '',
}) {
  const qc = useQueryClient()
  const subject = String(row?.subject || '')
  const classification = String(
    docClassificationValue
    || attachment?.extracted_classification
    || attachment?.classification_hint
    || '',
  ).trim()
  const suggestedPattern = useMemo(() => extractSubjectBuzzword(subject), [subject])
  const [fieldKey, setFieldKey] = useState(
    classification && SCHEIN_CODES.has(classification)
      ? `doc_type_${classification}`
      : 'doc_type_subcontractor_timesheet',
  )
  const [pattern, setPattern] = useState(suggestedPattern)
  const [priority, setPriority] = useState(130)

  const showPanel = useMemo(() => {
    if (!subject && !attachment?.attachment_name) return false
    const uncertain = !classification || classification === 'other' || classification === 'other_proof'
    const subjectHint = /stunden|schein|pass|nachweis|bescheinig|versicher|steuer|a1|stapler|hebeb|schwei/i.test(subject)
    return uncertain || subjectHint
  }, [attachment?.attachment_name, classification, subject])

  const saveBuzzword = useMutation({
    mutationFn: (payload) => buzzwordsApi.create(payload),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['buzzwords'] })
    },
  })

  if (!showPanel) return null

  const docTypeOptions = docClassificationOptions.filter((opt) => SCHEIN_CODES.has(String(opt.value)))

  return (
    <div className="mt-2 rounded border border-warning/40 bg-warning/5 p-2.5">
      <p className="text-[10px] uppercase tracking-[0.16em] text-warning">Buzzword / Dokumenttyp</p>
      <p className="mt-1 text-[11px] text-text-muted">
        Matching prüft Betreff, Mailtext und Dokumenttext. Fehlende Varianten hier anlegen.
      </p>
      {suggestedPattern && !pattern && (
        <p className="mt-1 text-[11px] text-text-muted">
          Vorschlag aus Betreff: <span className="text-text-primary">{suggestedPattern}</span>
        </p>
      )}
      <div className="mt-2 grid gap-2 sm:grid-cols-2">
        <label className="text-[10px] uppercase tracking-[0.12em] text-text-muted">
          Dokumenttyp
          <select
            className="mt-0.5 w-full rounded border border-border-glow/50 bg-bg-base/30 px-2 py-1 text-xs"
            value={fieldKey.replace(/^doc_type_/, '')}
            onChange={(e) => {
              const code = e.target.value
              setFieldKey(`doc_type_${code}`)
            }}
          >
            {docTypeOptions.map((opt) => (
              <option key={opt.value} value={opt.value}>{opt.label}</option>
            ))}
          </select>
        </label>
        <label className="text-[10px] uppercase tracking-[0.12em] text-text-muted">
          Buzzword / Variante
          <input
            className="mt-0.5 w-full rounded border border-border-glow/50 bg-bg-base/30 px-2 py-1 text-xs"
            value={pattern}
            onChange={(e) => setPattern(e.target.value)}
            placeholder="z.B. stundennachweise"
          />
        </label>
        <label className="text-[10px] uppercase tracking-[0.12em] text-text-muted">
          Priorität
          <input
            type="number"
            className="mt-0.5 w-full rounded border border-border-glow/50 bg-bg-base/30 px-2 py-1 text-xs"
            value={priority}
            onChange={(e) => setPriority(Number(e.target.value) || 100)}
          />
        </label>
      </div>
      <button
        type="button"
        className="mt-2 rounded border border-warning/60 px-2 py-1 text-[10px] uppercase tracking-[0.16em] text-warning hover:bg-warning/10"
        disabled={!pattern.trim() || saveBuzzword.isPending}
        onClick={() => saveBuzzword.mutate({
          field_key: fieldKey,
          pattern: pattern.trim(),
          priority,
          is_active: true,
          is_regex: false,
        })}
      >
        {saveBuzzword.isPending ? 'Speichern…' : 'Buzzword speichern'}
      </button>
      {saveBuzzword.isSuccess && (
        <p className="mt-1 text-[11px] text-success">Buzzword gespeichert — beim nächsten Scan/Rescan aktiv.</p>
      )}
      {saveBuzzword.isError && (
        <p className="mt-1 text-[11px] text-danger">Speichern fehlgeschlagen.</p>
      )}
    </div>
  )
}
