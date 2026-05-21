import { createRoot } from 'react-dom/client'
import { CropPortraitModal } from './CropPortraitModal'

let host = null

export default function openCropPortrait({ contractorId, onSaved }) {
  if (!host) {
    host = document.createElement('div')
    document.body.appendChild(host)
  }
  const root = createRoot(host)
  const close = () => root.unmount()

  root.render(
    <CropPortraitModal
      contractorId={contractorId}
      onClose={close}
      onSaved={() => {
        onSaved?.()
        close()
      }}
    />,
  )
}
