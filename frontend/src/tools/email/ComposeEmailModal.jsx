import { useState } from 'react'
import { api } from '../../lib/api'

export function ComposeEmailModal({ to = '', subject = '', body = '', onClose, onSent }) {
  const [form, setForm] = useState({ to, subject, body })
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)

  async function send() {
    setBusy(true)
    setError(null)
    try {
      await api.post('/tools/email/send', {
        to: form.to.split(',').map((x) => x.trim()).filter(Boolean),
        subject: form.subject,
        body_html: form.body,
      })
      onSent?.()
      onClose?.()
    } catch (e) {
      setError(e.response?.data?.detail || e.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4">
      <div className="w-full max-w-xl rounded border border-border-glow bg-bg-base p-4">
        <h2 className="mb-3 text-sm font-semibold">E-Mail senden</h2>
        {error ? <p className="mb-2 text-xs text-red-400">{String(error)}</p> : null}
        <div className="space-y-2 text-sm">
          <input className="w-full rounded border border-border-glow bg-bg-base/40 p-2" placeholder="An" value={form.to} onChange={(e) => setForm((f) => ({ ...f, to: e.target.value }))} />
          <input className="w-full rounded border border-border-glow bg-bg-base/40 p-2" placeholder="Betreff" value={form.subject} onChange={(e) => setForm((f) => ({ ...f, subject: e.target.value }))} />
          <textarea className="min-h-32 w-full rounded border border-border-glow bg-bg-base/40 p-2" placeholder="Nachricht" value={form.body} onChange={(e) => setForm((f) => ({ ...f, body: e.target.value }))} />
        </div>
        <div className="mt-3 flex justify-end gap-2">
          <button type="button" className="rounded border border-border-glow px-3 py-1" onClick={onClose}>Abbrechen</button>
          <button type="button" className="rounded border border-border-glow px-3 py-1" disabled={busy} onClick={send}>Senden</button>
        </div>
      </div>
    </div>
  )
}

export async function openComposeEmail(props) {
  const { createRoot } = await import('react-dom/client')
  const host = document.createElement('div')
  document.body.appendChild(host)
  const root = createRoot(host)
  const close = () => {
    root.unmount()
    host.remove()
  }
  root.render(<ComposeEmailModal {...props} onClose={close} />)
}
