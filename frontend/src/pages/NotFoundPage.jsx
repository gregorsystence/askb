import { Link } from 'react-router-dom'
import { Card } from '../components/ui/Card'

export function NotFoundPage() {
  return (
    <div className="flex min-h-[60vh] items-center justify-center">
      <Card className="max-w-md text-center" title="404" subtitle="Seite nicht gefunden">
        <p className="mb-4 text-sm text-text-muted">
          Die angeforderte Seite existiert nicht oder wurde verschoben.
        </p>
        <Link to="/dashboard" className="askb-link text-sm">
          Zurueck zum Dashboard
        </Link>
      </Card>
    </div>
  )
}
