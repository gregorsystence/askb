import { Card } from '../components/ui/Card'
import { useQuery } from '@tanstack/react-query'
import { useAuth } from '../app/AuthProvider'
import { documentsApi } from '../lib/api'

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
  const expiringQuery = useQuery({
    queryKey: ['dashboard-expiring-certificates'],
    queryFn: () => documentsApi.expiringCertificates({ within_days: 30, limit: 200 }),
    refetchInterval: 60000,
  })
  const expiringItems = expiringQuery.data?.items || []
  const expiringCounts = expiringQuery.data?.counts || { expired: 0, soon: 0 }
  const expiringTotal = Number(expiringCounts.expired || 0) + Number(expiringCounts.soon || 0)
  const kpiRows = KPI.map((k) => (
    k.title === 'Ablaufende Scheine'
      ? { ...k, value: String(expiringTotal), hint: `${expiringCounts.expired || 0} abgelaufen / ${expiringCounts.soon || 0} läuft ab` }
      : k
  ))

  const formatDate = (value) => {
    if (!value) return '—'
    const d = new Date(value)
    if (Number.isNaN(d.getTime())) return value
    return d.toLocaleDateString('de-DE')
  }

  const mailtoHref = (row) => {
    const firstName = String(row.contractor_first_name || '').trim() || String(row.contractor_name || '').trim() || 'Hallo'
    const cert = String(row.document_type_label || row.document_type_code || 'Schein').trim()
    const when = formatDate(row.valid_until)
    const text = row.status === 'expired'
      ? `Hallo ${firstName}, dein ${cert} ist am ${when} abgelaufen. Bitte schnellstmöglich einreichen. Liebe Grüße Kai`
      : `Hallo ${firstName}, dein ${cert} läuft am ${when} ab. Bitte schnellstmöglich einreichen. Liebe Grüße Kai`
    const subject = row.status === 'expired'
      ? `${cert} abgelaufen`
      : `${cert} läuft bald ab`
    const targetMail = String(row.contractor_email || '').trim()
    if (!targetMail) return ''
    return `mailto:${encodeURIComponent(targetMail)}?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(text)}`
  }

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
        {kpiRows.map((k) => (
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
        title="Ablaufende Scheine"
        subtitle="Subunternehmer, Schein, Ablaufdatum, Mail-Aktion"
      >
        {expiringQuery.isLoading && (
          <p className="text-sm text-text-muted">Lade Einträge…</p>
        )}
        {expiringQuery.isError && (
          <p className="text-sm text-danger">
            Fehler beim Laden der Ablaufdaten.
          </p>
        )}
        {!expiringQuery.isLoading && !expiringQuery.isError && (
          <div className="overflow-x-auto">
            <table className="w-full table-fixed border-collapse text-xs">
              <thead>
                <tr className="border-b border-border-glow/40 text-left text-[10px] uppercase tracking-[0.16em] text-text-muted">
                  <th className="px-2 py-2">Status</th>
                  <th className="px-2 py-2">Subunternehmer</th>
                  <th className="px-2 py-2">Schein</th>
                  <th className="px-2 py-2">Ablaufdatum</th>
                  <th className="px-2 py-2">Mail</th>
                </tr>
              </thead>
              <tbody>
                {expiringItems.map((row) => {
                  const isExpired = row.status === 'expired'
                  const dotClass = isExpired ? 'text-danger' : 'text-warning'
                  const href = mailtoHref(row)
                  return (
                    <tr key={`${row.contractor_id}-${row.document_type_code}-${row.document_id}`} className="border-b border-border-glow/20">
                      <td className="px-2 py-2">
                        <span className={`text-sm ${dotClass}`}>●</span>
                      </td>
                      <td className="px-2 py-2 text-text-primary">
                        {row.contractor_name}{row.contractor_first_name ? ` ${row.contractor_first_name}` : ''}
                      </td>
                      <td className="px-2 py-2 text-text-primary">{row.document_type_label || row.document_type_code}</td>
                      <td className="px-2 py-2 text-text-primary">{formatDate(row.valid_until)}</td>
                      <td className="px-2 py-2">
                        {href ? (
                          <a
                            href={href}
                            className="rounded border border-border-glow/50 px-2 py-1 text-[10px] uppercase tracking-[0.16em] text-accent hover:bg-accent/10"
                            title="Mail öffnen"
                          >
                            Mail
                          </a>
                        ) : (
                          <span className="text-text-muted">keine E-Mail</span>
                        )}
                      </td>
                    </tr>
                  )
                })}
                {!expiringItems.length && (
                  <tr>
                    <td colSpan={5} className="px-2 py-3 text-sm text-text-muted">
                      Keine ablaufenden oder abgelaufenen Scheine im 30-Tage-Fenster.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        )}
      </Card>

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
