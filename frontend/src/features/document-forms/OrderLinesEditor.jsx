const LINE_COLUMNS = [
  { key: 'position', label: 'Pos.', type: 'text', width: 'w-16' },
  { key: 'description', label: 'Bezeichnung', type: 'text', width: 'flex-1' },
  { key: 'quantity', label: 'Menge', type: 'text', width: 'w-20' },
  { key: 'unit', label: 'Einh.', type: 'text', width: 'w-16' },
  { key: 'delivery_date', label: 'Liefertermin', type: 'date', width: 'w-36' },
  { key: 'unit_price', label: 'E-Preis', type: 'text', width: 'w-24' },
  { key: 'total_price', label: 'G-Preis', type: 'text', width: 'w-24' },
]

function emptyLine(nextNo) {
  return {
    line_no: nextNo,
    position: '',
    description: '',
    quantity: '',
    unit: '',
    delivery_date: '',
    unit_price: '',
    total_price: '',
  }
}

export function OrderLinesEditor({ value = [], onChange, readOnly = false }) {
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

  const totalSum = lines.reduce((sum, line) => {
    const raw = String(line?.total_price ?? '').replace(/\./g, '').replace(',', '.')
    const num = Number.parseFloat(raw)
    return Number.isFinite(num) ? sum + num : sum
  }, 0)

  return (
    <div className="flex flex-col gap-2 rounded-md border border-border/60 p-2">
      <div className="flex items-center justify-between">
        <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">
          Positionen ({lines.length}) · Σ {totalSum.toFixed(2)} €
        </span>
        {!readOnly && (
          <button type="button" className="askb-btn-ghost text-xs" onClick={addRow}>
            + Position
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
                title="Position entfernen"
                onClick={() => removeRow(idx)}
              >
                ×
              </button>
            )}
          </div>
        ))}
        {lines.length === 0 && (
          <p className="px-1 text-xs text-text-muted">Keine Positionen erkannt — manuell hinzufügen.</p>
        )}
      </div>
    </div>
  )
}

export default OrderLinesEditor
