import { Card } from '../components/ui/Card'
import { useAuth } from '../app/AuthProvider'

const KPI = [
  {
    title: 'Offene Abrechnungslaeufe',
    subtitle: 'Laufende Monatsabrechnungen',
    value: '—',
    hint: 'In Phase 2 aktiv.',
  },
  {
    title: 'Ablaufende Scheine',
    subtitle: 'A1, Stapler, Schweisser, Versicherung',
    value: '—',
    hint: 'In Phase 3 aktiv.',
  },
  {
    title: 'Fehlende Dokumente',
    subtitle: 'Pflichtdokumente je Subunternehmer',
    value: '—',
    hint: 'In Phase 3 aktiv.',
  },
  {
    title: 'Offene Review-Aufgaben',
    subtitle: 'Unklare Zuordnungen, Konflikte',
    value: '—',
    hint: 'In Phase 5/6 aktiv.',
  },
]

export function DashboardPage() {
  const { user } = useAuth()

  return (
    <div className="flex flex-col gap-6">
      <header>
        <p className="text-xs uppercase tracking-[0.32em] text-text-muted">
          Dashboard
        </p>
        <h1 className="mt-2 font-display text-3xl tracking-[0.16em] uppercase">
          Willkommen
          {user?.full_name ? `, ${user.full_name.split(' ')[0]}` : ''}.
        </h1>
        <p className="mt-2 max-w-2xl text-sm text-text-muted">
          Operations-, Dokumenten- und Abrechnungssystem. Phase 1 stellt die
          Authentifizierung und das Datenfundament bereit. Fachliche Module
          folgen in Phase 2 bis 7.
        </p>
      </header>

      <section className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {KPI.map((k) => (
          <Card key={k.title} title={k.title} subtitle={k.subtitle}>
            <div className="flex items-end justify-between gap-4">
              <div className="font-display text-5xl text-text-primary">
                {k.value}
              </div>
              <span className="text-[10px] uppercase tracking-[0.28em] text-text-faint">
                {k.hint}
              </span>
            </div>
          </Card>
        ))}
      </section>

      <Card
        title="Naechste Schritte"
        subtitle="Roadmap der naechsten Build-Phasen"
      >
        <ol className="flex flex-col gap-3 text-sm text-text-muted">
          <li>
            <span className="mr-2 font-display tracking-[0.16em] uppercase text-accent">
              Phase 2
            </span>
            Stammdaten: Kunden, Baustellen, Subunternehmer, Lieferanten (CRUD,
            Detailseiten, Suche).
          </li>
          <li>
            <span className="mr-2 font-display tracking-[0.16em] uppercase text-accent">
              Phase 3
            </span>
            Dokumente und Scheine, Upload, Ablauf-Monitoring, Pflichtdokumente
            je Subunternehmer.
          </li>
          <li>
            <span className="mr-2 font-display tracking-[0.16em] uppercase text-accent">
              Phase 4
            </span>
            Abrechnungslauf-Workflow, Matching, DOCX-Rechnungsgenerierung.
          </li>
          <li>
            <span className="mr-2 font-display tracking-[0.16em] uppercase text-accent">
              Phase 5
            </span>
            Importer fuer CSV / Excel mit Mapping- und Review-UI.
          </li>
          <li>
            <span className="mr-2 font-display tracking-[0.16em] uppercase text-accent">
              Phase 6/7
            </span>
            Klassifikation, Extraktion, Graph- und SharePoint-Anbindung,
            Buchhaltungsbutler.
          </li>
        </ol>
      </Card>
    </div>
  )
}
