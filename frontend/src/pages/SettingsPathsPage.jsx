import { useEffect, useState } from 'react'
import { api } from '../lib/api'

export function SettingsPathsPage() {
  const [rows, setRows] = useState([])
  const [error, setError] = useState(null)

  useEffect(() => {
    api.get('/storage-paths').then((r) => setRows(r.data)).catch((e) => setError(e.message))
  }, [])

  async function saveRow(row) {
    await api.patch(`/storage-paths/${row.id}`, {
      sharepoint_url: row.sharepoint_url,
      local_path_template: row.local_path_template,
      is_active: row.is_active,
    })
  }

  if (error) return <div className="p-6 text-sm text-red-400">{error}</div>

  return (
    <div className="p-6 space-y-4">
      <h1 className="text-lg font-semibold">Pfadverwaltung</h1>
      <p className="text-sm text-text-muted">SharePoint- und lokale Pfade je Dokumenttyp.</p>
      <div className="overflow-x-auto rounded border border-border-glow">
        <table className="min-w-full text-sm">
          <thead>
            <tr className="border-b border-border-glow text-left text-text-muted">
              <th className="p-2">Logical</th>
              <th className="p-2">Doc-Type</th>
              <th className="p-2">Lokal</th>
              <th className="p-2">SharePoint</th>
              <th className="p-2"></th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.id} className="border-b border-border-glow/40 align-top">
                <td className="p-2">{row.logical_name}</td>
                <td className="p-2">{row.document_type_code}</td>
                <td className="p-2">
                  <input
                    className="w-full rounded border border-border-glow bg-bg-base/40 p-1"
                    value={row.local_path_template}
                    onChange={(e) => setRows((prev) => prev.map((r) => (r.id === row.id ? { ...r, local_path_template: e.target.value } : r)))}
                  />
                </td>
                <td className="p-2">
                  <input
                    className="w-full rounded border border-border-glow bg-bg-base/40 p-1"
                    value={row.sharepoint_url || ''}
                    onChange={(e) => setRows((prev) => prev.map((r) => (r.id === row.id ? { ...r, sharepoint_url: e.target.value } : r)))}
                  />
                </td>
                <td className="p-2">
                  <button type="button" className="rounded border border-border-glow px-2 py-1" onClick={() => saveRow(row)}>
                    Speichern
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
