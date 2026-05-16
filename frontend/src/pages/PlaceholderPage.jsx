import { Card } from '../components/ui/Card'

export function PlaceholderPage({ title, phase, description }) {
  return (
    <div className="flex flex-col gap-6">
      <header>
        <p className="text-xs uppercase tracking-[0.32em] text-text-muted">
          {title}
        </p>
        <h1 className="mt-2 font-display text-3xl tracking-[0.16em] uppercase">
          {title}
        </h1>
      </header>

      <Card title="In Vorbereitung" subtitle={`Geplant fuer ${phase}`}>
        <p className="text-sm text-text-muted">{description}</p>
      </Card>
    </div>
  )
}
