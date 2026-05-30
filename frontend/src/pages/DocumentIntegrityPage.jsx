import { useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { documentIntegrityApi } from '../lib/api'

const KIND_LABELS = {
  hash_dup: 'Hash-Duplikat',
  content_dup: 'Inhalt-Duplikat',
  version_group: 'Versionsgruppe',
  orphan: 'Orphan-Datei',
  hash_mismatch: 'Hash-Mismatch',
  missing_file: 'Datei fehlt',
}

const CLASS_LABELS = {
  exact_duplicate: 'Exaktes Duplikat (committet)',
  content_match: 'Inhalt-Match',
  version_lineage: 'Version / Korrektur',
  unique: 'Neu',
}

function clip(value, max = 80) {
  const text = String(value || '').trim()
  if (!text) return '—'
  if (text.length <= max) return text
  return `${text.slice(0, max)}…`
}

export function DocumentIntegrityPage() {
  const queryClient = useQueryClient()
  const [hashInput, setHashInput] = useState('')
  const [checkResult, setCheckResult] = useState(null)
  const [activeTab, setActiveTab] = useState('dashboard')

  const statusQuery = useQuery({
    queryKey: ['document-integrity-status'],
    queryFn: documentIntegrityApi.scanStatus,
    refetchInterval: 30_000,
  })

  const auditQuery = useQuery({
    queryKey: ['document-integrity-audit'],
    queryFn: documentIntegrityApi.audit,
    enabled: activeTab === 'audit' || activeTab === 'dashboard',
  })

  const groupsQuery = useQuery({
    queryKey: ['document-integrity-groups'],
    queryFn: () => documentIntegrityApi.groups({ limit: 300 }),
    enabled: activeTab === 'groups',
  })

  const triggerScanMutation = useMutation({
    mutationFn: (mode) => documentIntegrityApi.triggerScan(mode),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['document-integrity-status'] })
      queryClient.invalidateQueries({ queryKey: ['document-integrity-audit'] })
      queryClient.invalidateQueries({ queryKey: ['document-integrity-groups'] })
    },
  })

  const checkHashMutation = useMutation({
    mutationFn: (hash) => documentIntegrityApi.checkHash(hash),
    onSuccess: (data) => setCheckResult(data),
  })

  const checkFileMutation = useMutation({
    mutationFn: (file) => documentIntegrityApi.checkFile(file),
    onSuccess: (data) => setCheckResult(data),
  })

  const findingsByKind = auditQuery.data?.findings_by_kind || {}
  const summary = useMemo(() => {
    const counts = {}
    for (const [kind, rows] of Object.entries(findingsByKind)) {
      counts[kind] = Array.isArray(rows) ? rows.length : 0
    }
    return counts
  }, [findingsByKind])

  return (
    <div className="space-y-6 p-6">
      <div>
        <h1 className="text-xl font-semibold text-text-primary">Archiv-Integrität</h1>
        <p className="mt-1 text-sm text-text-muted">
          Abgleich committeter Dokumente gegen lokale Archive (Hash-first, dann Inhalt). Getrennt von Mail-Stage.
        </p>
      </div>

      <div className="flex flex-wrap gap-2">
        {['dashboard', 'groups', 'audit', 'check'].map((tab) => (
          <button
            key={tab}
            type="button"
            className={`rounded border px-3 py-1 text-xs uppercase tracking-wider ${
              activeTab === tab
                ? 'border-accent-soft/80 text-text-primary'
                : 'border-border-glow/40 text-text-muted'
            }`}
            onClick={() => setActiveTab(tab)}
          >
            {tab === 'dashboard' ? 'Dashboard' : tab === 'groups' ? 'Gruppen' : tab === 'audit' ? 'Audit' : 'Einzelcheck'}
          </button>
        ))}
      </div>

      {activeTab === 'dashboard' && (
        <section className="space-y-4 rounded border border-border-glow/40 p-4">
          <h2 className="text-sm font-medium text-text-primary">Scan-Status</h2>
          {statusQuery.data?.running ? (
            <p className="text-warning text-sm">Scan läuft ({statusQuery.data.running.mode}) …</p>
          ) : null}
          {statusQuery.data?.latest ? (
            <div className="text-sm text-text-muted space-y-1">
              <p>Letzter Lauf: {statusQuery.data.latest.finished_at || '—'}</p>
              <p>Modus: {statusQuery.data.latest.mode}</p>
              <p>Dateien gescannt: {statusQuery.data.latest.files_scanned}</p>
              <p>Gehasht: {statusQuery.data.latest.files_hashed}</p>
              <p>Findings: {statusQuery.data.latest.findings_count}</p>
            </div>
          ) : (
            <p className="text-sm text-text-muted">Noch kein Scan — Cron oder manuellen Lauf starten.</p>
          )}
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              className="rounded border border-accent-soft/60 px-3 py-1 text-xs text-text-primary"
              disabled={triggerScanMutation.isPending}
              onClick={() => triggerScanMutation.mutate('delta')}
            >
              Delta-Scan
            </button>
            <button
              type="button"
              className="rounded border border-warning/60 px-3 py-1 text-xs text-warning"
              disabled={triggerScanMutation.isPending}
              onClick={() => triggerScanMutation.mutate('full')}
            >
              Full-Scan
            </button>
          </div>
          {Object.keys(summary).length > 0 && (
            <ul className="text-sm text-text-muted">
              {Object.entries(summary).map(([kind, count]) => (
                <li key={kind}>
                  {KIND_LABELS[kind] || kind}: {count}
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      {activeTab === 'groups' && (
        <section className="rounded border border-border-glow/40 p-4">
          <h2 className="mb-3 text-sm font-medium text-text-primary">Gruppen (letzter Scan)</h2>
          {!groupsQuery.data?.groups?.length ? (
            <p className="text-sm text-text-muted">Keine Gruppen — Scan ausführen.</p>
          ) : (
            <div className="max-h-[32rem] overflow-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="text-text-muted">
                    <th className="p-2">Art</th>
                    <th className="p-2">Gruppe</th>
                    <th className="p-2">Hash</th>
                    <th className="p-2">Pfad / Row</th>
                  </tr>
                </thead>
                <tbody>
                  {groupsQuery.data.groups.map((row) => (
                    <tr key={row.id} className="border-t border-border-glow/20">
                      <td className="p-2">{KIND_LABELS[row.kind] || row.kind}</td>
                      <td className="p-2">{clip(row.group_id, 16)}</td>
                      <td className="p-2 font-mono">{clip(row.content_hash, 12)}</td>
                      <td className="p-2">{clip(row.file_path || row.row_id, 40)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}

      {activeTab === 'audit' && (
        <section className="rounded border border-border-glow/40 p-4">
          <h2 className="mb-3 text-sm font-medium text-text-primary">Audit-Snapshot</h2>
          {!auditQuery.data?.run ? (
            <p className="text-sm text-text-muted">Kein Snapshot.</p>
          ) : (
            <pre className="max-h-[28rem] overflow-auto rounded bg-black/20 p-3 text-[11px] text-text-muted">
              {JSON.stringify(auditQuery.data, null, 2)}
            </pre>
          )}
        </section>
      )}

      {activeTab === 'check' && (
        <section className="space-y-4 rounded border border-border-glow/40 p-4">
          <h2 className="text-sm font-medium text-text-primary">Einzelcheck (live Hash)</h2>
          <div className="flex flex-wrap items-center gap-2">
            <input
              type="text"
              className="min-w-[16rem] rounded border border-border-glow/40 bg-transparent px-2 py-1 text-sm"
              placeholder="SHA256 Hash"
              value={hashInput}
              onChange={(e) => setHashInput(e.target.value)}
            />
            <button
              type="button"
              className="rounded border border-accent-soft/60 px-3 py-1 text-xs"
              disabled={!hashInput.trim() || checkHashMutation.isPending}
              onClick={() => checkHashMutation.mutate(hashInput.trim())}
            >
              Hash prüfen
            </button>
            <label className="cursor-pointer rounded border border-accent-soft/60 px-3 py-1 text-xs">
              Datei hochladen
              <input
                type="file"
                className="hidden"
                onChange={(e) => {
                  const file = e.target.files?.[0]
                  if (file) checkFileMutation.mutate(file)
                }}
              />
            </label>
          </div>
          {checkResult && (
            <div className="rounded border border-border-glow/30 p-3 text-sm">
              <p>
                Klasse:{' '}
                <span className="text-text-primary">
                  {CLASS_LABELS[checkResult.integrity_class] || checkResult.integrity_class}
                </span>
              </p>
              <p className="font-mono text-xs text-text-muted">Hash: {checkResult.content_hash}</p>
              {checkResult.hash_matches?.length > 0 && (
                <p className="text-success">Committete Treffer: {checkResult.hash_matches.length}</p>
              )}
              {checkResult.content_matches?.length > 0 && (
                <p className="text-warning">Inhalt-Matches: {checkResult.content_matches.length}</p>
              )}
            </div>
          )}
        </section>
      )}

      <p className="text-xs text-text-muted">
        Stage-Hinweise in der Klassifizierung sind unabhängig —{' '}
        <Link to="/dokumente/klassifizierung" className="text-accent-soft underline">
          Klassifizierung
        </Link>
      </p>
    </div>
  )
}
