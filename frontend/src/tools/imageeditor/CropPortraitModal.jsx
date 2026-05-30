import { useEffect, useRef, useState } from 'react'
import Cropper from 'cropperjs'
import 'cropperjs/dist/cropper.css'
import { imageeditorApi } from './imageeditorApi'

export function CropPortraitModal({ contractorId, onClose, onSaved }) {
  const imgRef = useRef(null)
  const cropperRef = useRef(null)
  const [scheine, setScheine] = useState([])
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    imageeditorApi.listScheinThumbnails(contractorId).then(setScheine).catch((e) => setError(e.message))
  }, [contractorId])

  useEffect(() => {
    return () => {
      cropperRef.current?.destroy()
      cropperRef.current = null
    }
  }, [])

  function initCropper(src) {
    if (!imgRef.current) return
    imgRef.current.src = src
    imgRef.current.onload = () => {
      cropperRef.current?.destroy()
      cropperRef.current = new Cropper(imgRef.current, {
        aspectRatio: 2 / 3,
        viewMode: 1,
      })
    }
  }

  async function onUpload(ev) {
    const file = ev.target.files?.[0]
    if (!file) return
    initCropper(URL.createObjectURL(file))
  }

  async function onPickSchein(documentId) {
    setBusy(true)
    setError(null)
    try {
      await imageeditorApi.portraitFromSchein(contractorId, documentId)
      // Portrait GET requires auth; fetch as an authenticated blob instead of a raw <img src>.
      const blobUrl = await imageeditorApi.portraitBlobUrl(contractorId)
      initCropper(blobUrl)
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  async function onSave() {
    if (!cropperRef.current) {
      setError('Kein Bild geladen')
      return
    }
    setBusy(true)
    setError(null)
    try {
      const canvas = cropperRef.current.getCroppedCanvas({ width: 512, height: 768 })
      const blob = await new Promise((resolve) => canvas.toBlob(resolve, 'image/jpeg', 0.9))
      const file = new File([blob], 'user_portrait.jpg', { type: 'image/jpeg' })
      await imageeditorApi.uploadPortrait(contractorId, file)
      onSaved?.()
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4">
      <div className="max-h-[90vh] w-full max-w-3xl overflow-auto rounded border border-border-glow bg-bg-base p-4">
        <div className="mb-3 flex items-center justify-between">
          <h2 className="text-sm font-semibold">Portrait bearbeiten</h2>
          <button type="button" onClick={onClose}>Schließen</button>
        </div>
        {error ? <p className="mb-2 text-xs text-red-400">{error}</p> : null}
        <div className="mb-3 flex flex-wrap gap-2">
          <label className="cursor-pointer rounded border border-border-glow px-2 py-1 text-xs">
            Bild hochladen
            <input type="file" accept="image/*" className="hidden" onChange={onUpload} />
          </label>
          <button type="button" className="rounded border border-border-glow px-2 py-1 text-xs" disabled={busy} onClick={onSave}>
            Speichern
          </button>
        </div>
        <div className="mb-3 max-h-40 overflow-y-auto rounded border border-border-glow/40 p-2">
          <p className="mb-1 text-[10px] uppercase text-text-faint">Aus Schein (PDF Seite 1)</p>
          <div className="flex flex-wrap gap-2">
            {scheine.map((s) => (
              <button
                key={s.document_id}
                type="button"
                className="rounded border border-border-glow px-2 py-1 text-xs"
                onClick={() => onPickSchein(s.document_id)}
              >
                {s.file_name}
              </button>
            ))}
          </div>
        </div>
        <div className="max-h-[50vh] overflow-hidden">
          <img ref={imgRef} alt="Crop" className="max-w-full" />
        </div>
      </div>
    </div>
  )
}
