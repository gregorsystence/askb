import { useQuery } from '@tanstack/react-query'
import { finanzenApi } from '../lib/api'

export function AbrechnungslaeufePage() {
  const query = useQuery({
    queryKey: ['finanzen-abrechnungslaeufe'],
    queryFn: () => finanzenApi.abrechnungslaeufe.list(),
  })

  return (
    <div className="flex flex-col gap-6">
      <header>
        <p className="text-xs uppercase tracking-[0.32em] text-text-muted">Finanzen / Steuer</p>
        <h1 className="mt-2 font-display text-3xl tracking-[0.16em] uppercase">Abrechnungsläufe</h1>
        <p className="mt-2 text-sm text-text-muted">
          Monatliche Abrechnungsläufe je Kunde — API-Anbindung folgt in Phase 4 der Roadmap.
        </p>
      </header>
      <div className="askb-card p-6 text-sm text-text-muted">
        Status: {query.data?.phase || 'stub'} · Einträge: {query.data?.total ?? 0}
      </div>
    </div>
  )
}
