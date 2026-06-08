const LINE_COLUMNS = [
  { key: 'datum', label: 'Datum', type: 'date', width: 'w-36' },
  { key: 'kommt_zeit', label: 'Von', type: 'text', width: 'w-20' },
  { key: 'geht_zeit', label: 'Bis', type: 'text', width: 'w-20' },
  { key: 'abzug_pause', label: 'Pause', type: 'text', width: 'w-20' },
  { key: 'stunden_arbeitszeit', label: 'Stunden', type: 'text', width: 'w-24' },
  { key: 'subunternehmer_name', label: 'Mitarbeiter', type: 'text', width: 'flex-1' },
]

function emptyLine(nextNo) {
  return { line_no: nextNo, datum: '', kommt_zeit: '', geht_zeit: '', abzug_pause: '', stunden_arbeitszeit: '', subunternehmer_name: '' }
}

export function TimesheetLinesEditor({ value = [], onChange, readOnly = false }) {
  const lines = Array.isArray(value) ? value : []

  const update = (idx, key, val) => {
    if (!onChange || readOnly) return
    const next = lines.map((line, i) => (i === idx ? { ...line, [key]: val } : line))
    onChange(next)
  }

  const addRow = () => {
    if (!onChange || readOnly) return
    onChange([...lines, emptyLine(lines.length + 1)])
  }

  const removeRow = (idx) => {
    if (!onChange || readOnly) return
    onChange(lines.filter((_, i) => i !== idx).map((line, i) => ({ ...line, line_no: i + 1 })))
  }

  const totalHours = lines.reduce((sum, line) => {
    const raw = String(line?.stunden_arbeitszeit ?? '').replace(',', '.')
    const num = Number.parseFloat(raw)
    return Number.isFinite(num) ? sum + num : sum
  }, 0)

  return (
    <div className="flex flex-col gap-2 rounded-md border border-border/60 p-2">
      <div className="flex items-center justify-between">
        <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">
          Zeilen ({lines.length}) · Σ {totalHours.toFixed(2)} h
        </span>
        {!readOnly && (
          <button type="button" className="askb-btn-ghost text-xs" onClick={addRow}>
            + Zeile
          </button>
        )}
      </div>

      {lines.length > 0 && (
        <div className="hidden gap-2 px-1 text-[10px] uppercase tracking-[0.12em] text-text-muted md:flex">
          {LINE_COLUMNS.map((col) => (
            <span key={col.key} className={col.width}>{col.label}</span>
          ))}
          {!readOnly && <span className="w-8" />}
        </div>
      )}

      <div className="flex flex-col gap-1">
        {lines.map((line, idx) => (
          <div key={line?.line_no ?? idx} className="flex flex-wrap items-center gap-2 md:flex-nowrap">
            {LINE_COLUMNS.map((col) => (
              <input
                key={col.key}
                className={`askb-input text-xs ${col.width}`}
                disabled={readOnly}
                type={col.type === 'date' ? 'date' : 'text'}
                value={String(line?.[col.key] ?? '')}
                onChange={(e) => update(idx, col.key, e.target.value)}
              />
            ))}
            {!readOnly && (
              <button
                type="button"
                className="askb-btn-ghost w-8 text-xs text-danger"
                title="Zeile entfernen"
                onClick={() => removeRow(idx)}
              >
                ×
              </button>
            )}
          </div>
        ))}
        {lines.length === 0 && (
          <p className="px-1 text-xs text-text-muted">Keine Zeilen erkannt — manuell hinzufügen oder Vision-OCR starten.</p>
        )}
      </div>
    </div>
  )
}

export default TimesheetLinesEditor

// ---------------------------------------------------------------------------
// TimesheetEmployeesEditor — multi-employee group UI for Tisoware documents
// ---------------------------------------------------------------------------

import { useState } from 'react'

/**
 * One collapsible employee card.  Shows identity, a contractor <select>,
 * per-day lines editor, and read-only Ist/Saldo totals.
 */
function EmployeeCard({ emp, readOnly, onUpdate }) {
  const [open, setOpen] = useState(true)

  const matches = Array.isArray(emp.worker_matches) ? emp.worker_matches : []
  // Gather all candidate options from all match entries
  const allCandidates = matches.flatMap((m) =>
    Array.isArray(m.candidates) ? m.candidates : (m.contractor_id ? [{ contractor_id: m.contractor_id, label: m.contractor_label || m.query_name }] : [])
  )
  // Deduplicate by contractor_id
  const seen = new Set()
  const candidateOptions = allCandidates.filter((c) => {
    if (!c.contractor_id || seen.has(c.contractor_id)) return false
    seen.add(c.contractor_id)
    return true
  })

  const selectedId = emp.worker_entity_id || ''
  const totals = emp.totals || {}
  const lines = Array.isArray(emp.lines) ? emp.lines : []

  return (
    <div className="rounded-md border border-border/60">
      {/* Header row */}
      <button
        type="button"
        className="flex w-full items-center justify-between gap-2 px-3 py-2 text-left hover:bg-surface-alt"
        onClick={() => setOpen((v) => !v)}
      >
        <span className="flex flex-col">
          <span className="text-xs font-medium text-text">
            {emp.worker_name || '—'}
          </span>
          <span className="text-[10px] text-text-muted">
            Personalnr. {emp.personalnr} · {emp.period_label} · {lines.length} Zeilen
            {totals.istzeit ? ` · Ist ${totals.istzeit}h` : ''}
          </span>
        </span>
        <span className="text-[10px] text-text-muted">{open ? '▲' : '▼'}</span>
      </button>

      {open && (
        <div className="flex flex-col gap-2 border-t border-border/40 px-3 py-2">
          {/* Worker entity select */}
          <label className="flex flex-col gap-1">
            <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">
              Subunternehmer zuordnen
            </span>
            {candidateOptions.length > 0 ? (
              <select
                className="askb-input text-xs"
                disabled={readOnly}
                value={selectedId}
                onChange={(e) => onUpdate({ worker_entity_id: e.target.value || null })}
              >
                <option value="">— nicht zugeordnet —</option>
                {candidateOptions.map((c) => (
                  <option key={c.contractor_id} value={c.contractor_id}>
                    {c.label || c.contractor_id}
                  </option>
                ))}
              </select>
            ) : (
              <div className="flex flex-col gap-1">
                <span className="inline-flex w-fit items-center rounded px-2 py-0.5 text-[10px] font-medium bg-warning/15 text-warning">
                  Kein automatischer Treffer
                </span>
                {!readOnly && (
                  <input
                    className="askb-input text-xs"
                    placeholder="UUID manuell eingeben…"
                    value={selectedId}
                    onChange={(e) => onUpdate({ worker_entity_id: e.target.value || null })}
                  />
                )}
              </div>
            )}
          </label>

          {/* Totals summary */}
          {(totals.bruttosollzeit || totals.istzeit || totals.saldo) && (
            <div className="flex flex-wrap gap-3 text-[11px] text-text-muted">
              {totals.bruttosollzeit && <span>Soll: <strong>{totals.bruttosollzeit}</strong></span>}
              {totals.istzeit && <span>Ist: <strong className="text-text">{totals.istzeit}</strong></span>}
              {totals.saldo && <span>Saldo: <strong>{totals.saldo}</strong></span>}
            </div>
          )}

          {/* Per-employee day lines */}
          <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Tageszeilen</span>
          <TimesheetLinesEditor
            value={lines}
            readOnly={readOnly}
            onChange={(nextLines) => onUpdate({ lines: nextLines })}
          />
        </div>
      )}
    </div>
  )
}

/**
 * Renders one collapsible card per Tisoware employee.
 *
 * Props:
 *   value     – employees[] from document_prefill.employees
 *   onChange  – (nextEmployees: any[]) => void
 *   readOnly  – boolean
 */
export function TimesheetEmployeesEditor({ value = [], onChange, readOnly = false }) {
  const employees = Array.isArray(value) ? value : []

  const updateEmployee = (idx, patch) => {
    if (!onChange || readOnly) return
    onChange(employees.map((emp, i) => (i === idx ? { ...emp, ...patch } : emp)))
  }

  if (!employees.length) {
    return (
      <p className="px-1 text-xs text-text-muted">
        Keine Tisoware-Mitarbeiter erkannt — Volltext-OCR starten oder Dokument manuell erfassen.
      </p>
    )
  }

  const totalLines = employees.reduce((sum, e) => sum + (Array.isArray(e.lines) ? e.lines.length : 0), 0)

  return (
    <div className="flex flex-col gap-2">
      <div className="text-[10px] uppercase tracking-[0.16em] text-text-muted">
        {employees.length} Mitarbeiter · {totalLines} Zeilen gesamt
      </div>
      {employees.map((emp, idx) => (
        <EmployeeCard
          key={emp.personalnr ?? idx}
          emp={emp}
          readOnly={readOnly}
          onUpdate={(patch) => updateEmployee(idx, patch)}
        />
      ))}
    </div>
  )
}
