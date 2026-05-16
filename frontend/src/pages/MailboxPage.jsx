import { useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { documentsApi, emailStageApi } from '../lib/api'

function formatDate(value) {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString('de-DE')
}

function clip(value, max = 120) {
  const text = (value || '').trim()
  if (!text) return '—'
  if (text.length <= max) return text
  return `${text.slice(0, max)}…`
}

const ENTITY_OPTIONS = [
  { value: '', label: 'Alle Entitäten' },
  { value: 'subunternehmer', label: 'Subunternehmer' },
  { value: 'kunde', label: 'Kunde' },
  { value: 'mandant', label: 'Mandant' },
  { value: 'lieferant', label: 'Lieferant' },
  { value: 'unknown', label: 'Unbekannt' },
]

export function MailboxPage() {
  const [q, setQ] = useState('')
  const [classificationType, setClassificationType] = useState('')
  const [entityKind, setEntityKind] = useState('')
  const [selectedFolderId, setSelectedFolderId] = useState('')
  const [selectedThreadKey, setSelectedThreadKey] = useState('')

  const documentTypesQuery = useQuery({
    queryKey: ['document-types-mailbox-page'],
    queryFn: documentsApi.documentTypes,
  })
  const foldersQuery = useQuery({
    queryKey: ['mailbox-v2-folders'],
    queryFn: () => emailStageApi.mailboxFolders({}),
    refetchInterval: 15000,
  })
  const messagesQuery = useQuery({
    queryKey: ['mailbox-v2-messages', q, classificationType, entityKind, selectedFolderId],
    queryFn: () =>
      emailStageApi.mailboxMessages({
        folder_id: selectedFolderId || undefined,
        q: q || undefined,
        classification_type: classificationType || undefined,
        entity_kind: entityKind || undefined,
        limit: 500,
      }),
    refetchInterval: 8000,
  })
  const threadsQuery = useQuery({
    queryKey: ['mailbox-v2-threads', q, classificationType, entityKind, selectedFolderId],
    queryFn: () =>
      emailStageApi.mailboxThreads({
        folder_id: selectedFolderId || undefined,
        q: q || undefined,
        classification_type: classificationType || undefined,
        entity_kind: entityKind || undefined,
        limit: 200,
      }),
    refetchInterval: 8000,
  })
  const threadDetailQuery = useQuery({
    queryKey: ['mailbox-v2-thread-detail', selectedThreadKey],
    queryFn: () => emailStageApi.mailboxThreadDetail(selectedThreadKey),
    enabled: Boolean(selectedThreadKey),
    refetchInterval: 8000,
  })

  const rows = messagesQuery.data?.items || []
  const folders = foldersQuery.data?.items || []
  const threads = threadsQuery.data?.items || []
  const detailMessages = threadDetailQuery.data?.messages || []
  const classificationOptions = useMemo(
    () => (documentTypesQuery.data || []).map((docType) => ({ value: docType.code, label: docType.label_de || docType.code })),
    [documentTypesQuery.data],
  )

  const openThread = (threadKey) => {
    if (!threadKey) return
    setSelectedThreadKey(threadKey)
  }

  return (
    <div className="-mx-4 flex w-[calc(100%+2rem)] flex-col gap-6 px-4 md:-mx-8 md:w-[calc(100%+4rem)] md:px-8">
      <header>
        <p className="text-xs uppercase tracking-[0.32em] text-text-muted">Mailbox / Klassifiziert</p>
        <h1 className="mt-2 font-display text-3xl tracking-[0.16em] uppercase">E-Mail-Postfach</h1>
        <p className="mt-2 text-sm text-text-muted">
          Verlaufsansicht fuer klassifizierte/gematchte E-Mails inkl. Ordnerbaum und Thread-Detail.
        </p>
      </header>

      <section className="askb-card w-full p-5">
        <p className="text-xs uppercase tracking-[0.24em] text-text-muted">Filter</p>
        <div className="mt-3 grid gap-3 md:grid-cols-4">
          <input className="askb-input" placeholder="Suche Betreff/Absender/Text..." value={q} onChange={(e) => setQ(e.target.value)} />
          <select className="askb-input" value={classificationType} onChange={(e) => setClassificationType(e.target.value)}>
            <option value="">Alle Klassifizierungen</option>
            {classificationOptions.map((opt) => (
              <option key={opt.value} value={opt.value}>{opt.label}</option>
            ))}
          </select>
          <select className="askb-input" value={entityKind} onChange={(e) => setEntityKind(e.target.value)}>
            {ENTITY_OPTIONS.map((opt) => (
              <option key={opt.value || 'all'} value={opt.value}>{opt.label}</option>
            ))}
          </select>
          <button type="button" className="askb-input text-left" onClick={() => setSelectedFolderId('')}>
            {selectedFolderId ? 'Alle Ordner anzeigen' : 'Ordnerfilter aktiv: Alle'}
          </button>
        </div>
      </section>

      <section className="grid gap-4 xl:grid-cols-[280px_minmax(0,1fr)_minmax(0,1fr)]">
        <div className="askb-card p-4">
          <p className="text-xs uppercase tracking-[0.24em] text-text-muted">Ordner ({foldersQuery.data?.total || 0})</p>
          <div className="mt-3 max-h-[62vh] overflow-auto space-y-1">
            {folders.map((folder) => (
              <button
                key={folder.id}
                type="button"
                onClick={() => setSelectedFolderId(folder.folder_id_o365)}
                className={[
                  'w-full rounded px-2 py-2 text-left text-xs',
                  selectedFolderId === folder.folder_id_o365 ? 'bg-accent-soft text-text-primary' : 'hover:bg-bg-elev text-text-muted',
                ].join(' ')}
                style={{ paddingLeft: `${8 + Math.max(0, folder.depth) * 14}px` }}
              >
                <div className="flex items-center justify-between gap-2">
                  <span>{folder.display_name}</span>
                  <span className="text-[10px]">{folder.message_count || 0}</span>
                </div>
              </button>
            ))}
            {!folders.length && <p className="text-xs text-text-muted">Keine Ordnerdaten vorhanden.</p>}
          </div>
        </div>

        <div className="askb-card p-4">
          <p className="text-xs uppercase tracking-[0.24em] text-text-muted">
            E-Mail-Liste ({messagesQuery.data?.total || 0}) / Threads ({threadsQuery.data?.total || 0})
          </p>
          <div className="mt-3 max-h-[62vh] overflow-auto space-y-2">
            {rows.map((row) => (
              <button
                key={row.id}
                type="button"
                onClick={() => openThread(row.thread_key)}
                className={[
                  'w-full rounded border border-border-glow/40 p-3 text-left text-xs',
                  selectedThreadKey === row.thread_key ? 'bg-accent-soft/20 border-border-strong' : 'hover:bg-bg-elev/60',
                ].join(' ')}
              >
                <p className="text-text-primary">{clip(row.subject, 90)}</p>
                <p className="mt-1 text-text-muted">{clip(row.sender_name || row.sender_email, 60)}</p>
                <p className="mt-1 text-text-muted">
                  {formatDate(row.message_date)} · {row.classification_type || '—'} · {row.entity_kind || '—'}
                </p>
              </button>
            ))}
            {!rows.length && <p className="text-sm text-text-muted">Keine Mails gefunden.</p>}
          </div>
        </div>

        <div className="askb-card p-4">
          <p className="text-xs uppercase tracking-[0.24em] text-text-muted">Mailverlauf</p>
          <div className="mt-3 max-h-[62vh] overflow-auto space-y-2">
            {!selectedThreadKey && <p className="text-sm text-text-muted">Bitte einen Thread auswaehlen.</p>}
            {selectedThreadKey && threadDetailQuery.isLoading && <p className="text-sm text-text-muted">Thread wird geladen...</p>}
            {selectedThreadKey && !threadDetailQuery.isLoading && (
              <>
                <p className="text-xs text-text-muted">
                  Thread: {clip(selectedThreadKey, 64)} · {detailMessages.length} Nachricht(en)
                </p>
                {detailMessages.map((message) => (
                  <article key={message.id} className="rounded border border-border-glow/40 p-3 text-xs">
                    <p className="text-text-primary">{clip(message.subject, 110)}</p>
                    <p className="mt-1 text-text-muted">{clip(message.sender_name || message.sender_email, 70)}</p>
                    <p className="mt-1 text-text-muted">
                      {formatDate(message.message_date)} · {message.processing_state}
                    </p>
                  </article>
                ))}
                {!detailMessages.length && <p className="text-sm text-text-muted">Keine Nachrichten im Thread gefunden.</p>}
              </>
            )}
          </div>
        </div>
      </section>
    </div>
  )
}
