function barTone(percent) {
  if (percent >= 90) return 'bg-emerald-500'
  if (percent >= 55) return 'bg-amber-400'
  return 'bg-rose-500'
}

function MatchBar({ label, percent, detail }) {
  const safe = Math.max(0, Math.min(100, Number(percent) || 0))
  return (
    <div className="mt-1.5">
      <div className="mb-0.5 flex items-center justify-between text-[10px] text-text-muted">
        <span>{label}</span>
        <span>{safe}%</span>
      </div>
      <div className="h-1.5 w-full rounded bg-bg-base/60">
        <div className={`h-1.5 rounded transition-all duration-500 ${barTone(safe)}`} style={{ width: `${safe}%` }} />
      </div>
      {detail ? <p className="mt-0.5 truncate text-[9px] text-text-faint">{detail}</p> : null}
    </div>
  )
}

/** Mail + document matching bars (Absender column). Process bar optional (default off). */
export function StageMatchBars({
  processPercent,
  processDetail,
  mailPercent,
  mailDetail,
  documentPercent,
  documentDetail,
  showProcessBar = false,
  showDocumentBar = true,
  showMailBar = true,
  mailLabel = 'Mail-Matching',
}) {
  return (
    <div className="mt-1 rounded border border-border-glow/30 bg-bg-base/20 p-1.5">
      {showProcessBar ? (
        <MatchBar label="Prozess" percent={processPercent} detail={processDetail} />
      ) : null}
      {showMailBar ? (
        <MatchBar label={mailLabel} percent={mailPercent} detail={mailDetail} />
      ) : null}
      {showDocumentBar ? (
        <MatchBar label="Dokumenten-Matching" percent={documentPercent} detail={documentDetail} />
      ) : null}
    </div>
  )
}

export function percentFromFieldStatus(fieldStatus, keys, { optionalKeys = [] } = {}) {
  if (!fieldStatus || !keys.length) return 0
  let score = 0
  for (const key of keys) {
    const st = String(fieldStatus[key] || 'pending').toLowerCase()
    if (st === 'match') score += 1
    else if (st === 'pending' && optionalKeys.includes(key)) score += 0.5
  }
  return Math.round((score / keys.length) * 100)
}
