import { useEffect, useState } from 'react'
import { loadMailboxAttachmentBlob } from './mailboxAttachmentApi'
import { ensurePdfBlob } from '../../lib/blobUtils'

function readableError(err) {
  return err?.response?.data?.detail || err?.message || 'unbekannt'
}

export function MailboxAttachmentViewer({ attachment, emailId, onClose }) {
  const [blobUrl, setBlobUrl] = useState('')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  useEffect(() => {
    if (!attachment?.id || !emailId) return undefined
    let cancelled = false
    setLoading(true)
    setError('')

    loadMailboxAttachmentBlob({ attachment, emailId })
      .then(({ blob, contentType }) => {
        if (cancelled) return
        const nextUrl = URL.createObjectURL(
          ensurePdfBlob(blob, { filename: attachment.attachment_name, contentType }),
        )
        setBlobUrl((prev) => {
          if (prev) URL.revokeObjectURL(prev)
          return nextUrl
        })
        setLoading(false)
      })
      .catch((err) => {
        if (cancelled) return
        setError(readableError(err))
        setLoading(false)
      })

    return () => {
      cancelled = true
      setBlobUrl((prev) => {
        if (prev) URL.revokeObjectURL(prev)
        return ''
      })
    }
  }, [attachment, emailId])

  if (!attachment) return null

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4" onClick={onClose}>
      <section
        className="askb-card max-h-[92vh] w-full max-w-6xl overflow-auto p-5"
        onClick={(event) => event.stopPropagation()}
      >
        <div className="flex flex-wrap items-start justify-between gap-3 border-b border-border-glow pb-2">
          <div>
            <p className="text-xs uppercase tracking-[0.24em] text-text-muted">Anhang-Viewer</p>
            <p className="mt-1 text-sm text-text-primary">{attachment.attachment_name || 'Anhang'}</p>
            <p className="mt-1 text-xs text-text-muted">
              {attachment.classification_type || '—'}
              {attachment.storage_data_table ? ` · ${attachment.storage_data_table}` : ''}
              {attachment.viewer_kind ? ` · ${attachment.viewer_kind}` : ''}
            </p>
          </div>
          <div className="flex items-center gap-2">
            {blobUrl && (
              <a
                className="rounded border border-accent-soft/60 px-3 py-1 text-[10px] uppercase tracking-[0.16em] text-text-primary hover:bg-accent-soft/10"
                href={blobUrl}
                download={attachment.attachment_name || 'anhang'}
              >
                Download
              </a>
            )}
            <button
              type="button"
              className="rounded border border-border-glow/60 px-3 py-1 text-[10px] uppercase tracking-[0.16em] text-text-muted hover:text-text-primary"
              onClick={onClose}
            >
              Schließen
            </button>
          </div>
        </div>

        <div className="mt-3 rounded border border-border-glow/40 bg-bg-base/20 p-2">
          {loading && <p className="px-2 py-3 text-sm text-text-muted">Datei wird geladen…</p>}
          {!loading && error && <p className="px-2 py-3 text-sm text-danger">Viewer-Fehler: {error}</p>}
          {!loading && !error && blobUrl && (
            <iframe title="mailbox-attachment-viewer" src={blobUrl} className="h-[68vh] w-full" />
          )}
        </div>
      </section>
    </div>
  )
}
