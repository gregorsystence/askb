import { useEffect, useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { contractorsApi } from '../../lib/api'

const FIELDS = [
  ['contractor_name', 'Nachname'],
  ['contractor_first_name', 'Vorname'],
  ['contractor_email', 'E-Mail'],
  ['contractor_phone', 'Telefon'],
  ['contractor_street', 'Straße'],
  ['contractor_house_number', 'Hausnummer'],
  ['contractor_postal_code', 'PLZ'],
  ['contractor_city', 'Ort'],
  ['contractor_country', 'Land'],
  ['contractor_tax_id_pl_nip', 'NIP'],
  ['contractor_contract_nr_germany', 'Vertragsnr DE'],
  ['contractor_contract_nr_poland', 'Vertragsnr PL'],
  ['contractor_area', 'Bereich'],
  ['contractor_notes', 'Notizen'],
]

function toForm(data) {
  const out = {}
  for (const [key] of FIELDS) out[key] = data?.[key] ?? ''
  out.contractor_active = Boolean(data?.contractor_active ?? true)
  out.contractor_sstart = data?.contractor_sstart ?? ''
  out.contractor_default_hourly_rate = data?.contractor_default_hourly_rate ?? ''
  return out
}

export function ContractorEditDrawer({ contractorId, open, onClose, onSaved }) {
  const qc = useQueryClient()
  const [form, setForm] = useState(() => toForm(null))
  const [notice, setNotice] = useState('')

  const detailQuery = useQuery({
    queryKey: ['contractor-detail', contractorId],
    queryFn: () => contractorsApi.get(contractorId),
    enabled: Boolean(open && contractorId),
  })
  const suggestionsQuery = useQuery({
    queryKey: ['contractor-ocr-suggestions', contractorId],
    queryFn: () => contractorsApi.ocrSuggestions(contractorId),
    enabled: Boolean(open && contractorId),
  })

  useEffect(() => {
    if (detailQuery.data) setForm(toForm(detailQuery.data))
  }, [detailQuery.data])

  const suggestions = suggestionsQuery.data?.suggestions || {}
  const emptyCount = useMemo(
    () => FIELDS.reduce((sum, [key]) => sum + (!String(form[key] ?? '').trim() ? 1 : 0), 0),
    [form],
  )

  const saveMutation = useMutation({
    mutationFn: () => contractorsApi.update(contractorId, {
      ...form,
      contractor_sstart: form.contractor_sstart || null,
      contractor_default_hourly_rate:
        form.contractor_default_hourly_rate === '' ? null : Number(String(form.contractor_default_hourly_rate).replace(',', '.')),
    }),
    onSuccess: (saved) => {
      setNotice('Gespeichert.')
      setForm(toForm(saved))
      qc.invalidateQueries({ queryKey: ['contractors-list'] })
      qc.invalidateQueries({ queryKey: ['contractor-detail', contractorId] })
      onSaved?.(saved)
    },
    onError: (err) => setNotice(`Fehler: ${err?.response?.data?.detail || err?.message || 'unbekannt'}`),
  })

  if (!open) return null

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/60">
      <div className="h-full w-full max-w-3xl overflow-y-auto bg-bg-elev p-6 shadow-2xl">
        <div className="flex items-start justify-between gap-3">
          <div>
            <p className="text-xs uppercase tracking-[0.24em] text-text-muted">Contractor-Stammdaten</p>
            <p className="mt-1 text-sm text-text-muted">Leere Felder: {emptyCount}</p>
          </div>
          <button
            type="button"
            className="rounded border border-border-glow/60 px-3 py-1 text-xs uppercase tracking-[0.18em] text-text-muted hover:border-accent-soft/60 hover:text-text-primary"
            onClick={onClose}
          >
            Schließen
          </button>
        </div>

        {notice && <p className="mt-3 text-xs text-text-muted">{notice}</p>}

        <div className="mt-4 grid gap-3 sm:grid-cols-2">
          {FIELDS.map(([key, label]) => {
            const isEmpty = !String(form[key] ?? '').trim()
            const opts = suggestions[key] || []
            return (
              <label key={key} className="flex flex-col gap-1">
                <span className="text-[10px] uppercase tracking-[0.18em] text-text-muted">
                  {label}{isEmpty ? ' (leer)' : ''}
                </span>
                <input
                  className={`askb-input ${isEmpty ? 'border-warning/60' : ''}`}
                  value={form[key]}
                  onChange={(e) => setForm((p) => ({ ...p, [key]: e.target.value }))}
                />
                {opts.length > 0 && (
                  <div className="flex flex-wrap gap-1">
                    {opts.map((v, i) => (
                      <button
                        key={`${key}-${i}`}
                        type="button"
                        className="rounded border border-accent-soft/40 bg-accent-soft/10 px-2 py-0.5 text-[10px] text-text-primary hover:bg-accent-soft/20"
                        onClick={() => setForm((p) => ({ ...p, [key]: v }))}
                      >
                        {String(v)}
                      </button>
                    ))}
                  </div>
                )}
              </label>
            )
          })}
          <label className="flex items-center gap-2 text-sm text-text-primary">
            <input
              type="checkbox"
              checked={Boolean(form.contractor_active)}
              onChange={(e) => setForm((p) => ({ ...p, contractor_active: e.target.checked }))}
            />
            Aktiv
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-[10px] uppercase tracking-[0.18em] text-text-muted">Startdatum</span>
            <input
              type="date"
              className="askb-input"
              value={form.contractor_sstart}
              onChange={(e) => setForm((p) => ({ ...p, contractor_sstart: e.target.value }))}
            />
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-[10px] uppercase tracking-[0.18em] text-text-muted">Stundensatz</span>
            <input
              className="askb-input"
              value={form.contractor_default_hourly_rate}
              onChange={(e) => setForm((p) => ({ ...p, contractor_default_hourly_rate: e.target.value }))}
            />
          </label>
        </div>

        <div className="mt-5 flex flex-wrap gap-2 border-t border-border-glow/40 pt-4">
          <button
            type="button"
            className="askb-button-primary px-4 py-2 text-xs uppercase tracking-[0.18em]"
            onClick={() => saveMutation.mutate()}
            disabled={saveMutation.isPending}
          >
            {saveMutation.isPending ? 'Speichert…' : 'Speichern'}
          </button>
        </div>
      </div>
    </div>
  )
}
