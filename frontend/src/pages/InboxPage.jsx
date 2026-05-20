import { useNavigate } from 'react-router-dom'
import { Card } from '../components/ui/Card'

export function InboxPage() {
  const navigate = useNavigate()

  return (
    <div className="flex flex-col gap-6">
      <header>
        <p className="text-xs uppercase tracking-[0.32em] text-text-muted">Import / Inbox</p>
        <h1 className="mt-2 font-display text-3xl tracking-[0.16em] uppercase">
          Import Dashboard
        </h1>
      </header>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <section
          className="askb-card cursor-pointer p-6 transition hover:border-border-strong hover:bg-bg-elev/40"
          onClick={() => navigate('/inbox/sharepoint-import')}
        >
          <p className="text-xs uppercase tracking-[0.24em] text-text-muted">Import Script</p>
          <h2 className="mt-2 font-display text-2xl uppercase tracking-[0.14em] text-text-primary">
            Subunternehmer- und Scheineimport (SharePoint)
          </h2>
          <p className="mt-2 text-sm text-text-muted">
            Klick auf diese Box startet den Wizard mit Verzeichnisvorschau, contractorweisem Zyklus
            und Fehler-Visor.
          </p>
          <div className="mt-4 inline-flex rounded border border-border-glow px-3 py-1.5 text-xs uppercase tracking-[0.18em] text-text-primary">
            Zum Wizard
          </div>
        </section>

        <section
          className="askb-card cursor-pointer p-6 transition hover:border-border-strong hover:bg-bg-elev/40"
          onClick={() => navigate('/inbox/email-import')}
        >
          <p className="text-xs uppercase tracking-[0.24em] text-text-muted">Import Script</p>
          <h2 className="mt-2 font-display text-2xl uppercase tracking-[0.14em] text-text-primary">
            E-Mail-Import (Stage 1)
          </h2>
          <p className="mt-2 text-sm text-text-muted">
            Liest kai@askb.eu aus und zeigt alle Mails mit Anhängen inklusive Prematching und
            editierbarer Klassifizierung.
          </p>
          <div className="mt-4 inline-flex rounded border border-border-glow px-3 py-1.5 text-xs uppercase tracking-[0.18em] text-text-primary">
            Zum Wizard
          </div>
        </section>

        <section
          className="askb-card cursor-pointer p-6 transition hover:border-border-strong hover:bg-bg-elev/40"
          onClick={() => navigate('/dokumente/rechnungen/buchhaltungsbutlerlist')}
        >
          <p className="text-xs uppercase tracking-[0.24em] text-text-muted">Import Script</p>
          <h2 className="mt-2 font-display text-2xl uppercase tracking-[0.14em] text-text-primary">
            Buchhaltungsbutler-Synchronisation
          </h2>
          <p className="mt-2 text-sm text-text-muted">
            Einzeltest pro Rechnung gegen BuchhaltungsButler: Vorhanden prüfen, Status pullen,
            Konto validieren und Upload mit sichtbarem API-Response.
          </p>
          <div className="mt-4 inline-flex rounded border border-border-glow px-3 py-1.5 text-xs uppercase tracking-[0.18em] text-text-primary">
            Zum Wizard
          </div>
        </section>
      </div>

      <Card title="Weitere Skripte" subtitle="Platzhalter fuer zusaetzliche Importprozesse">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="text-sm text-text-muted">
            Hier koennen spaeter weitere Import- und Wartungsskripte als eigene Start-Boxen ergänzt
            werden.
          </p>
          <button
            type="button"
            className="rounded border border-accent-soft/60 bg-accent-soft/10 px-3 py-1.5 text-xs uppercase tracking-[0.18em] text-text-primary hover:bg-accent-soft/20"
            onClick={() => navigate('/inbox/sharepoint-migration')}
          >
            SharePoint Dateinamen-Sync
          </button>
        </div>
      </Card>
    </div>
  )
}
