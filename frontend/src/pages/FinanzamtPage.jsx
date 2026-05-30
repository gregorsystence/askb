import { useEffect, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { finanzenApi, mandantsApi } from '../lib/api'
import { FinanzamtContactsTab } from '../features/finanzamt/FinanzamtContactsTab'

const TABS = [
  { id: 'contacts', label: 'Kontakte' },
  { id: 'documents', label: 'Dokumente' },
  { id: 'cases', label: 'Fälle' },
]

export function FinanzamtPage() {
  const [tab, setTab] = useState('contacts')
  const [mandantId, setMandantId] = useState('')

  const mandantsQuery = useQuery({
    queryKey: ['mandants'],
    queryFn: () => mandantsApi.list(),
  })

  useEffect(() => {
    if (mandantId || !mandantsQuery.data?.length) return
    const askb = mandantsQuery.data.find((m) => /askb/i.test(String(m.company_name || '')))
    setMandantId(String((askb || mandantsQuery.data[0]).id))
  }, [mandantsQuery.data, mandantId])

  const documentsQuery = useQuery({
    queryKey: ['finanzamt-documents', mandantId],
    queryFn: () => finanzenApi.finanzamt.listDocuments({ mandant_id: mandantId || undefined }),
    enabled: tab === 'documents' && Boolean(mandantId?.trim()),
  })
  const casesQuery = useQuery({
    queryKey: ['finanzamt-cases', mandantId],
    queryFn: () => finanzenApi.finanzamt.listCases({ mandant_id: mandantId || undefined }),
    enabled: tab === 'cases' && Boolean(mandantId?.trim()),
  })

  const rows =
    tab === 'documents' ? documentsQuery.data || []
    : tab === 'cases' ? casesQuery.data || []
    : []

  const mandants = mandantsQuery.data || []

  return (
    <div className="flex flex-col gap-6">
      <header>
        <p className="text-xs uppercase tracking-[0.32em] text-text-muted">Finanzen / Steuer</p>
        <h1 className="mt-2 font-display text-3xl tracking-[0.16em] uppercase">Finanzamt</h1>
      </header>

      <div className="askb-card flex flex-wrap items-end gap-3 p-4">
        <label className="text-xs uppercase tracking-[0.2em] text-text-muted">
          Mandant
          <select
            className="mt-1 block w-80 rounded border border-border-glow bg-bg-elev px-3 py-2 text-sm"
            value={mandantId}
            onChange={(e) => setMandantId(e.target.value)}
          >
            <option value="">— Mandant wählen —</option>
            {mandants.map((m) => (
              <option key={m.id} value={m.id}>
                {m.company_name}
              </option>
            ))}
          </select>
        </label>
        <div className="flex gap-2">
          {TABS.map((t) => (
            <button
              key={t.id}
              type="button"
              onClick={() => setTab(t.id)}
              className={[
                'rounded border px-3 py-1.5 text-xs uppercase tracking-[0.16em]',
                tab === t.id ? 'border-border-strong bg-accent-soft text-text-primary' : 'border-border-glow text-text-muted',
              ].join(' ')}
            >
              {t.label}
            </button>
          ))}
        </div>
      </div>

      {tab === 'contacts' && (
        <FinanzamtContactsTab
          mandantId={mandantId.trim()}
          mandantLabel={mandants.find((m) => String(m.id) === mandantId)?.company_name || ''}
        />
      )}

      {tab !== 'contacts' && (
        <div className="askb-card overflow-x-auto p-4">
          {!mandantId.trim() ? (
            <p className="text-sm text-text-muted">Bitte Mandant auswählen.</p>
          ) : (
            <table className="min-w-full text-sm">
              <thead>
                <tr className="text-left text-xs uppercase tracking-[0.16em] text-text-muted">
                  {tab === 'documents' && (<><th className="py-2 pr-4">Titel</th><th className="py-2 pr-4">Datum</th><th className="py-2 pr-4">Typ</th></>)}
                  {tab === 'cases' && (<><th className="py-2 pr-4">Titel</th><th className="py-2 pr-4">Status</th><th className="py-2 pr-4">Frist</th></>)}
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr key={row.id} className="border-t border-border-glow/40">
                    {tab === 'documents' && (<><td className="py-2 pr-4">{row.title}</td><td className="py-2 pr-4">{row.document_date || '—'}</td><td className="py-2 pr-4">{row.doc_type || '—'}</td></>)}
                    {tab === 'cases' && (<><td className="py-2 pr-4">{row.title}</td><td className="py-2 pr-4">{row.status}</td><td className="py-2 pr-4">{row.deadline || '—'}</td></>)}
                  </tr>
                ))}
                {rows.length === 0 && (
                  <tr><td className="py-4 text-text-muted" colSpan={3}>Keine Einträge.</td></tr>
                )}
              </tbody>
            </table>
          )}
        </div>
      )}
    </div>
  )
}
