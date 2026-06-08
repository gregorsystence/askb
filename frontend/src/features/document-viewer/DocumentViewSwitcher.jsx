import { useEffect, useState } from 'react'
import { ensurePdfBlob } from '../../lib/blobUtils'

function looksPolishOriginal(text) {
  const low = String(text || '').toLowerCase()
  return /\b(wystawiono|nabywca|sprzedawca|faktura|kwota|zł|pln|nip)\b/.test(low)
}

export function DocumentViewSwitcher({
  doc,
  fileBlobLoader,
  germanText,
  polishText,
  showPolish,
  minContentHeight = 320,
  textRows = 14,
}) {
  const [view, setView] = useState('document')
  const [blobUrl, setBlobUrl] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    if (view !== 'document' || !doc?.id) {
      setBlobUrl((prev) => {
        if (prev) URL.revokeObjectURL(prev)
        return ''
      })
      return undefined
    }
    let cancelled = false
    setLoading(true)
    setError('')
    fileBlobLoader(doc.id)
      .then(({ blob, contentType }) => {
        if (cancelled) return
        const filename = doc.filename || doc.attachment_name || doc.new_filename || doc.original_filename || ''
        const url = URL.createObjectURL(ensurePdfBlob(blob, { filename, contentType }))
        setBlobUrl((prev) => {
          if (prev) URL.revokeObjectURL(prev)
          return url
        })
        setLoading(false)
      })
      .catch((err) => {
        if (cancelled) return
        setError(err?.message || 'Laden fehlgeschlagen')
        setLoading(false)
      })
    return () => {
      cancelled = true
      setBlobUrl((prev) => {
        if (prev) URL.revokeObjectURL(prev)
        return ''
      })
    }
  }, [view, doc?.id, fileBlobLoader])

  const tabs = [
    { id: 'document', label: 'Dokument ansehen' },
    { id: 'de', label: 'Text Deutsch' },
  ]
  if (showPolish) {
    tabs.push({ id: 'pl', label: 'Text Polnisch' })
  }

  return (
    <div className="rounded border border-border-glow bg-bg-base/40 p-4">
      <div className="flex flex-wrap justify-end gap-2">
        {tabs.map((tab) => (
          <button
            key={tab.id}
            type="button"
            className={`rounded border px-2 py-1 text-[10px] uppercase tracking-[0.14em] ${
              view === tab.id
                ? 'border-accent-soft/60 bg-accent-soft/10 text-text-primary'
                : 'border-border-glow/60 text-text-muted hover:text-text-primary'
            }`}
            onClick={(event) => {
              event.stopPropagation()
              setView(tab.id)
            }}
          >
            {tab.label}
          </button>
        ))}
      </div>
      <div className="mt-3" style={{ minHeight: `${minContentHeight}px` }}>
        {view === 'document' && (
          <>
            {loading && <p className="text-sm text-text-muted">Dokument wird geladen…</p>}
            {error && <p className="text-sm text-danger">{error}</p>}
            {blobUrl && (
              <iframe
                title={`doc-${doc.id}`}
                src={blobUrl}
                className="w-full bg-white"
                style={{ minHeight: `${minContentHeight}px` }}
              />
            )}
          </>
        )}
        {view === 'de' && (
          <textarea
            readOnly
            value={germanText || '—'}
            rows={textRows}
            className="w-full resize-none border-0 bg-transparent p-0 text-sm leading-relaxed text-text-primary outline-none"
            onClick={(event) => event.stopPropagation()}
          />
        )}
        {view === 'pl' && (
          <textarea
            readOnly
            value={polishText || '—'}
            rows={textRows}
            className="w-full resize-none border-0 bg-transparent p-0 text-sm leading-relaxed text-text-primary outline-none"
            onClick={(event) => event.stopPropagation()}
          />
        )}
      </div>
    </div>
  )
}

export { looksPolishOriginal }
