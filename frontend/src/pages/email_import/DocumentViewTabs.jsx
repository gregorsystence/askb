import { useEffect, useState } from 'react'
import { emailStageApi } from '../../lib/api'

function attachmentKind(att) {
  const mime = String(att?.mime_type || '').toLowerCase()
  const name = String(att?.attachment_name || '').toLowerCase()
  if (mime.includes('pdf') || name.endsWith('.pdf')) return 'pdf'
  if (mime.startsWith('image/') || /\.(png|jpe?g|gif|webp)$/i.test(name)) return 'image'
  return 'other'
}

/**
 * Preview / Text DE / Text PL tabs for a single stage attachment.
 * Used only under "Dokument ansehen" in the inline classification panel.
 */
export function DocumentViewTabs({ attachment, renderPreview }) {
  const [viewTab, setViewTab] = useState('preview')
  const [previewObjectUrl, setPreviewObjectUrl] = useState(null)
  const [previewError, setPreviewError] = useState(null)

  const kind = attachmentKind(attachment)
  const usePdfPreview = kind === 'pdf' || Boolean(attachment?.preview_pdf_available)

  useEffect(() => {
    setViewTab('preview')
  }, [attachment?.id])

  useEffect(() => {
    if (viewTab !== 'preview' || !attachment?.id || typeof renderPreview === 'function') return undefined
    let active = true
    let objectUrl = null
    setPreviewError(null)
    setPreviewObjectUrl(null)
    ;(async () => {
      try {
        const params = usePdfPreview ? { variant: 'preview' } : {}
        const { blob } = await emailStageApi.attachmentFileBlob(attachment.id, params)
        if (!active) return
        // Defensive MIME repair: a PDF served as application/octet-stream renders blank in the
        // iframe. Re-wrap the blob with the correct type so the browser shows the preview.
        let usableBlob = blob
        const blobType = String(blob?.type || '').toLowerCase()
        if (usePdfPreview && (!blobType || blobType === 'application/octet-stream')) {
          usableBlob = new Blob([blob], { type: 'application/pdf' })
        }
        objectUrl = URL.createObjectURL(usableBlob)
        setPreviewObjectUrl(objectUrl)
      } catch (err) {
        if (active) {
          setPreviewError(err?.response?.data?.detail || err?.message || 'Preview fehlgeschlagen')
        }
      }
    })()
    return () => {
      active = false
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [attachment?.id, viewTab, usePdfPreview])

  const textDe = String(
    attachment?.invoice_text_german || attachment?.translation_text_de || '',
  ).trim()
  const textPl = String(
    attachment?.invoices_text_original || attachment?.ocr_text || '',
  ).trim()

  return (
    <div>
      <div className="mb-2 flex flex-wrap items-center gap-2">
        {['preview', 'text_de', 'text_pl'].map((tab) => (
          <button
            key={tab}
            type="button"
            className={`rounded border px-2 py-1 text-[10px] uppercase tracking-[0.16em] ${
              viewTab === tab
                ? 'border-accent-soft/80 text-accent-soft'
                : 'border-border-glow/50 text-text-muted hover:text-text-primary'
            }`}
            onClick={() => setViewTab(tab)}
          >
            {tab === 'preview' ? 'Preview' : tab === 'text_de' ? 'Text DE' : 'Text PL'}
          </button>
        ))}
      </div>

      {viewTab === 'preview' && (
        <>
          {typeof renderPreview === 'function' ? (
            renderPreview()
          ) : (
            <>
              {previewError && (
                <p className="text-xs text-warning">{String(previewError)}</p>
              )}
              {!previewError && previewObjectUrl && usePdfPreview && (
                <iframe title={`preview-${attachment.id}`} src={previewObjectUrl} className="h-[70vh] w-full" />
              )}
              {!previewError && previewObjectUrl && !usePdfPreview && kind === 'image' && (
                <img
                  src={previewObjectUrl}
                  alt={attachment.attachment_name || attachment.id}
                  className="max-h-[70vh] w-auto"
                />
              )}
              {!previewError && previewObjectUrl && !usePdfPreview && kind === 'other' && (
                <a className="text-sm text-accent-soft underline" href={previewObjectUrl} target="_blank" rel="noreferrer">
                  Download / In neuem Tab öffnen
                </a>
              )}
              {!previewError && !previewObjectUrl && (
                <p className="text-xs text-text-muted">Preview wird geladen…</p>
              )}
            </>
          )}
        </>
      )}

      {viewTab === 'text_de' && (
        <pre className="max-h-[70vh] overflow-auto whitespace-pre-wrap text-[11px] text-text-primary">
          {textDe || '— kein deutscher Text —'}
        </pre>
      )}

      {viewTab === 'text_pl' && (
        <pre className="max-h-[70vh] overflow-auto whitespace-pre-wrap text-[11px] text-text-primary">
          {textPl || '— kein Originaltext —'}
        </pre>
      )}
    </div>
  )
}
