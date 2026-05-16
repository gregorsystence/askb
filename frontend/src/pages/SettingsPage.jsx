import { Card } from '../components/ui/Card'
import { useAuth } from '../app/AuthProvider'

function Field({ label, value }) {
  return (
    <div className="flex flex-col gap-1 border-b border-border-glow py-2 last:border-b-0">
      <span className="text-[10px] uppercase tracking-[0.28em] text-text-muted">
        {label}
      </span>
      <span className="text-sm text-text-primary">{value || '—'}</span>
    </div>
  )
}

export function SettingsPage() {
  const { user } = useAuth()

  return (
    <div className="flex flex-col gap-6">
      <header>
        <p className="text-xs uppercase tracking-[0.32em] text-text-muted">
          Einstellungen
        </p>
        <h1 className="mt-2 font-display text-3xl tracking-[0.16em] uppercase">
          Profil
        </h1>
      </header>

      <Card title="Konto" subtitle="Aktuell angemeldeter Benutzer">
        <Field label="Name" value={user?.full_name} />
        <Field label="E-Mail" value={user?.email} />
        <Field label="Rolle" value={user?.role} />
        <Field
          label="Letzte Anmeldung"
          value={
            user?.last_login_at
              ? new Date(user.last_login_at).toLocaleString('de-DE')
              : '—'
          }
        />
      </Card>

      <Card
        title="Weitere Einstellungen"
        subtitle="Benutzerverwaltung, Audit-Log, Vorlagen"
      >
        <p className="text-sm text-text-muted">
          Verwaltung weiterer Benutzer, Audit-Log-Ansicht und Rechnungsvorlagen
          folgen ab Phase 2.
        </p>
      </Card>
    </div>
  )
}
