import { useCallback, useEffect, useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { authApi, documentsApi, emailStageApi, mandantContactsApi, mandantsApi } from '../lib/api'
import { MailboxAttachmentViewer } from '../features/mailbox/MailboxAttachmentViewer'
import {
  buildAskSignatureHtml,
  buildMailboxBodyHtml,
  resolveSignatureContact,
} from '../lib/emailSignature'
import { MailBodyView } from '../tools/email/MailBodyView'
import {
  filterAttachmentClassificationDocumentTypes,
  filterMailTypeDocumentTypes,
  loadMailboxAttachmentBlob,
} from '../features/mailbox/mailboxAttachmentApi'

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

function formatSender(name, email) {
  const n = String(name || '').trim()
  const e = String(email || '').trim()
  if (n && e) return `${n} <${e}>`
  return e || n || '—'
}

function toIsoDateStart(value) {
  if (!value) return undefined
  return `${value}T00:00:00.000Z`
}

function toIsoDateEnd(value) {
  if (!value) return undefined
  return `${value}T23:59:59.999Z`
}

const ENTITY_OPTIONS = [
  { value: '', label: 'Alle Entitäten' },
  { value: 'subunternehmer', label: 'Subunternehmer' },
  { value: 'kunde', label: 'Kunde' },
  { value: 'mandant', label: 'Mandant' },
  { value: 'lieferant', label: 'Lieferant' },
  { value: 'unknown', label: 'Unbekannt' },
]

const ATTACHMENT_FILTER_OPTIONS = [
  { value: '', label: 'Alle Mails' },
  { value: 'true', label: 'Mit Anhang' },
  { value: 'false', label: 'Ohne Anhang' },
]

function emptyComposeForm() {
  return {
    to: '',
    cc: '',
    subject: '',
    body_text: '',
    document_type_code: '',
    entity_kind: '',
  }
}

export function MailboxPage() {
  const qc = useQueryClient()
  const [q, setQ] = useState('')
  const [mailTypeCode, setMailTypeCode] = useState('')
  const [attachmentClassificationCode, setAttachmentClassificationCode] = useState('')
  const [entityKind, setEntityKind] = useState('')
  const [dateFrom, setDateFrom] = useState('')
  const [dateTo, setDateTo] = useState('')
  const [hasAttachmentsFilter, setHasAttachmentsFilter] = useState('')
  const [selectedFolderId, setSelectedFolderId] = useState('')
  const [selectedMessageId, setSelectedMessageId] = useState('')
  const [selectedMailbox, setSelectedMailbox] = useState('')
  const [detailNotice, setDetailNotice] = useState('')
  const [showThread, setShowThread] = useState(false)
  const [viewerAttachment, setViewerAttachment] = useState(null)
  const [composeOpen, setComposeOpen] = useState(false)
  const [composeMode, setComposeMode] = useState('new')
  const [composeForm, setComposeForm] = useState(emptyComposeForm)
  const [composeUploads, setComposeUploads] = useState([])
  const [composeNotice, setComposeNotice] = useState('')
  const [dragActive, setDragActive] = useState(false)

  const documentTypesQuery = useQuery({
    queryKey: ['document-types-mailbox-page'],
    queryFn: documentsApi.documentTypes,
  })
  const authUserQuery = useQuery({
    queryKey: ['auth-me-mailbox'],
    queryFn: authApi.me,
  })
  const mandantsQuery = useQuery({
    queryKey: ['mandants-mailbox-signature'],
    queryFn: () => mandantsApi.list({}),
  })
  const contactsQuery = useQuery({
    queryKey: ['mandant-contacts-mailbox-signature'],
    queryFn: () => mandantContactsApi.list({}),
  })
  const signatureMandant = useMemo(() => {
    const active = (mandantsQuery.data || []).filter((row) => row.status === 'active')
    return active.find((row) => String(row.company_name || '').toLowerCase().includes('askb')) || active[0] || null
  }, [mandantsQuery.data])
  const signatureContact = useMemo(
    () => resolveSignatureContact(contactsQuery.data || [], authUserQuery.data?.email),
    [contactsQuery.data, authUserQuery.data?.email],
  )
  const allDocumentTypes = documentTypesQuery.data || []
  const mailTypeOptions = useMemo(
    () => filterMailTypeDocumentTypes(allDocumentTypes).map((docType) => ({
      value: docType.code,
      label: docType.label_de || docType.code,
    })),
    [allDocumentTypes],
  )
  const attachmentClassificationOptions = useMemo(
    () => filterAttachmentClassificationDocumentTypes(allDocumentTypes, entityKind || null).map((docType) => ({
      value: docType.code,
      label: docType.label_de || docType.code,
    })),
    [allDocumentTypes, entityKind],
  )
  const composeTypeOptions = useMemo(
    () => filterMailTypeDocumentTypes(allDocumentTypes).map((docType) => ({
      value: docType.code,
      label: docType.label_de || docType.code,
    })),
    [allDocumentTypes],
  )

  const foldersQuery = useQuery({
    queryKey: ['mailbox-v2-folders'],
    queryFn: () => emailStageApi.mailboxFolders({}),
    refetchInterval: 15000,
  })
  const messagesQuery = useQuery({
    queryKey: [
      'mailbox-v2-messages',
      q,
      mailTypeCode,
      attachmentClassificationCode,
      entityKind,
      selectedFolderId,
      dateFrom,
      dateTo,
      hasAttachmentsFilter,
    ],
    queryFn: () =>
      emailStageApi.mailboxMessages({
        folder_id: selectedFolderId || undefined,
        q: q || undefined,
        mail_type_code: mailTypeCode || undefined,
        attachment_classification_code: attachmentClassificationCode || undefined,
        entity_kind: entityKind || undefined,
        date_from: toIsoDateStart(dateFrom),
        date_to: toIsoDateEnd(dateTo),
        has_attachments: hasAttachmentsFilter === '' ? undefined : hasAttachmentsFilter === 'true',
        limit: 500,
      }),
    refetchInterval: 8000,
  })
  const messageDetailQuery = useQuery({
    queryKey: ['mailbox-v2-message-detail', selectedMessageId, selectedMailbox],
    queryFn: () =>
      emailStageApi.mailboxMessageDetail(selectedMessageId, {
        mailbox: selectedMailbox || undefined,
      }),
    enabled: Boolean(selectedMessageId),
    refetchInterval: 8000,
  })
  const threadDetailQuery = useQuery({
    queryKey: ['mailbox-v2-thread-detail', messageDetailQuery.data?.thread_key],
    queryFn: () => emailStageApi.mailboxThreadDetail(messageDetailQuery.data.thread_key),
    enabled: Boolean(showThread && messageDetailQuery.data?.thread_key),
    refetchInterval: 8000,
  })

  const rows = messagesQuery.data?.items || []
  const folders = foldersQuery.data?.items || []
  const detail = messageDetailQuery.data

  const listError = foldersQuery.error || messagesQuery.error
  const detailError = messageDetailQuery.error

  useEffect(() => {
    if (!detailError) {
      setDetailNotice('')
      return
    }
    const status = detailError?.response?.status
    const detailText = detailError?.response?.data?.detail || detailError?.message || 'unbekannt'
    if (status === 404) {
      setDetailNotice('Mail nicht mehr im Archiv (nur committed documents_email).')
      setSelectedMessageId('')
      setSelectedMailbox('')
      setViewerAttachment(null)
      return
    }
    setDetailNotice(`Mail-Detail Fehler: ${detailText}`)
  }, [detailError])

  const uploadMutation = useMutation({
    mutationFn: (file) => emailStageApi.mailboxComposeUpload(file),
    onSuccess: (data) => {
      setComposeUploads((prev) => [...prev, data])
    },
    onError: (err) => {
      setComposeNotice(err?.response?.data?.detail || err?.message || 'Upload fehlgeschlagen')
    },
  })

  const sendMutation = useMutation({
    mutationFn: (payload) => emailStageApi.mailboxSend(payload),
    onSuccess: () => {
      setComposeNotice('E-Mail gesendet.')
      setComposeOpen(false)
      setComposeForm(emptyComposeForm())
      setComposeUploads([])
      qc.invalidateQueries({ queryKey: ['mailbox-v2-messages'] })
      qc.invalidateQueries({ queryKey: ['mailbox-v2-folders'] })
      qc.invalidateQueries({ queryKey: ['mailbox-v2-message-detail'] })
    },
    onError: (err) => {
      setComposeNotice(err?.response?.data?.detail || err?.message || 'Versand fehlgeschlagen')
    },
  })

  const replyMutation = useMutation({
    mutationFn: ({ emailId, payload }) => emailStageApi.mailboxReply(emailId, payload),
    onSuccess: () => {
      setComposeNotice('Antwort gesendet.')
      setComposeOpen(false)
      setComposeForm(emptyComposeForm())
      setComposeUploads([])
      qc.invalidateQueries({ queryKey: ['mailbox-v2-messages'] })
      qc.invalidateQueries({ queryKey: ['mailbox-v2-message-detail'] })
    },
    onError: (err) => {
      setComposeNotice(err?.response?.data?.detail || err?.message || 'Antwort fehlgeschlagen')
    },
  })

  const openNewMail = useCallback(() => {
    setComposeMode('new')
    setComposeForm(emptyComposeForm())
    setComposeUploads([])
    setComposeNotice('')
    setComposeOpen(true)
  }, [])

  const openReply = useCallback(() => {
    if (!detail) return
    setComposeMode('reply')
    setComposeForm({
      to: detail.sender_email || '',
      cc: '',
      subject: detail.subject?.toLowerCase().startsWith('re:') ? detail.subject : `Re: ${detail.subject || ''}`,
      body_text: '',
      document_type_code: detail.classification_type || '',
      entity_kind: detail.entity_kind || '',
    })
    setComposeUploads([])
    setComposeNotice('')
    setComposeOpen(true)
  }, [detail])

  const handleDropFiles = useCallback(
    (files) => {
      for (const file of files) {
        uploadMutation.mutate(file)
      }
    },
    [uploadMutation],
  )

  async function submitCompose() {
    const uploadIds = composeUploads.map((u) => u.upload_id).filter(Boolean)
    let bodyHtml = null
    try {
      const signatureHtml = await buildAskSignatureHtml({
        mandant: signatureMandant,
        contact: signatureContact,
      })
      bodyHtml = buildMailboxBodyHtml(composeForm.body_text, signatureHtml)
    } catch (err) {
      setComposeNotice(err?.message || 'Signatur konnte nicht erzeugt werden')
      return
    }
    if (composeMode === 'reply' && selectedMessageId) {
      replyMutation.mutate({
        emailId: selectedMessageId,
        payload: {
          body_text: composeForm.body_text,
          body_html: bodyHtml,
          document_type_code: composeForm.document_type_code || null,
          attachment_upload_ids: uploadIds,
        },
      })
      return
    }
    sendMutation.mutate({
      to: composeForm.to.split(/[;,]/).map((v) => v.trim()).filter(Boolean),
      cc: composeForm.cc.split(/[;,]/).map((v) => v.trim()).filter(Boolean),
      subject: composeForm.subject,
      body_text: composeForm.body_text,
      body_html: bodyHtml,
      document_type_code: composeForm.document_type_code || null,
      entity_kind: composeForm.entity_kind || null,
      attachment_upload_ids: uploadIds,
    })
  }

  async function downloadAttachment(attachment) {
    try {
      const blob = await loadMailboxAttachmentBlob({ attachment, emailId: selectedMessageId })
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = attachment.attachment_name || 'attachment'
      link.click()
      URL.revokeObjectURL(url)
    } catch (err) {
      window.alert(err?.response?.data?.detail || err?.message || 'Download fehlgeschlagen')
    }
  }

  return (
    <div className="-mx-4 flex w-[calc(100%+2rem)] flex-col gap-6 px-4 md:-mx-8 md:w-[calc(100%+4rem)] md:px-8">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="text-xs uppercase tracking-[0.32em] text-text-muted">Mailbox / Klassifiziert</p>
          <h1 className="mt-2 font-display text-3xl tracking-[0.16em] uppercase">E-Mail-Postfach</h1>
          <p className="mt-2 text-sm text-text-muted">
            Archiv-Ansicht ausschließlich aus committed `documents_email` — Versand/Antwort weiterhin via Graph.
          </p>
        </div>
        <button type="button" className="askb-button-primary px-4 py-2 text-xs uppercase tracking-[0.18em]" onClick={openNewMail}>
          Neue E-Mail
        </button>
      </header>

      {listError && (
        <div className="rounded border border-danger/50 bg-danger/10 px-4 py-3 text-sm text-danger">
          Postfach konnte nicht geladen werden: {listError?.response?.data?.detail || listError?.message || 'unbekannt'}
        </div>
      )}

      <section className="askb-card w-full p-5">
        <p className="text-xs uppercase tracking-[0.24em] text-text-muted">Filter</p>
        <div className="mt-3 grid gap-3 md:grid-cols-3 xl:grid-cols-6">
          <input className="askb-input md:col-span-2" placeholder="Suche Betreff/Absender/Text..." value={q} onChange={(e) => setQ(e.target.value)} />
          <select
            className="askb-input"
            value={mailTypeCode}
            onChange={(e) => {
              setMailTypeCode(e.target.value)
              if (e.target.value) setAttachmentClassificationCode('')
            }}
          >
            <option value="">Alle Mail-Typen</option>
            {mailTypeOptions.map((opt) => (
              <option key={opt.value} value={opt.value}>{opt.label}</option>
            ))}
          </select>
          <select
            className="askb-input"
            value={attachmentClassificationCode}
            onChange={(e) => {
              setAttachmentClassificationCode(e.target.value)
              if (e.target.value) setMailTypeCode('')
            }}
          >
            <option value="">Alle Klassifizierungen</option>
            {attachmentClassificationOptions.map((opt) => (
              <option key={opt.value} value={opt.value}>{opt.label}</option>
            ))}
          </select>
          <select className="askb-input" value={entityKind} onChange={(e) => setEntityKind(e.target.value)}>
            {ENTITY_OPTIONS.map((opt) => (
              <option key={opt.value || 'all'} value={opt.value}>{opt.label}</option>
            ))}
          </select>
          <select className="askb-input" value={hasAttachmentsFilter} onChange={(e) => setHasAttachmentsFilter(e.target.value)}>
            {ATTACHMENT_FILTER_OPTIONS.map((opt) => (
              <option key={opt.value || 'all'} value={opt.value}>{opt.label}</option>
            ))}
          </select>
          <input className="askb-input" type="date" value={dateFrom} onChange={(e) => setDateFrom(e.target.value)} aria-label="Datum von" />
          <input className="askb-input" type="date" value={dateTo} onChange={(e) => setDateTo(e.target.value)} aria-label="Datum bis" />
          <button type="button" className="askb-input text-left" onClick={() => setSelectedFolderId('')}>
            {selectedFolderId ? 'Alle Ordner anzeigen' : 'Ordnerfilter aktiv: Alle'}
          </button>
        </div>
      </section>

      <section className="grid gap-4 xl:grid-cols-[280px_minmax(0,1fr)_minmax(0,1.2fr)]">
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
          <p className="text-xs uppercase tracking-[0.24em] text-text-muted">E-Mail-Liste ({messagesQuery.data?.total || 0})</p>
          <div className="mt-3 max-h-[62vh] overflow-auto space-y-2">
            {rows.map((row) => (
              <button
                key={row.id}
                type="button"
                onClick={() => {
                  setSelectedMessageId(row.id)
                  setSelectedMailbox(row.mailbox || '')
                  setShowThread(false)
                  setViewerAttachment(null)
                  setDetailNotice('')
                }}
                className={[
                  'w-full rounded border border-border-glow/40 p-3 text-left text-xs',
                  selectedMessageId === row.id ? 'bg-accent-soft/20 border-border-strong' : 'hover:bg-bg-elev/60',
                ].join(' ')}
              >
                <p className="text-text-primary">{clip(row.subject, 90)}</p>
                <p className="mt-1 text-text-muted">{formatSender(row.sender_name, row.sender_email)}</p>
                <p className="mt-1 text-text-muted">
                  {formatDate(row.message_date)} · {row.classification_type || '—'} · {row.entity_kind || '—'}
                  {row.has_attachments ? ' · Anhang' : ''}
                </p>
              </button>
            ))}
            {!rows.length && !messagesQuery.isLoading && <p className="text-sm text-text-muted">Keine Mails gefunden.</p>}
          </div>
        </div>

        <div className="askb-card p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-xs uppercase tracking-[0.24em] text-text-muted">Mail-Ansicht</p>
            {detail && (
              <div className="flex gap-2">
                <button type="button" className="rounded border border-border-glow/60 px-2 py-1 text-[10px] uppercase tracking-[0.14em] text-text-muted hover:text-text-primary" onClick={openReply}>
                  Antworten
                </button>
                <button
                  type="button"
                  className="rounded border border-border-glow/60 px-2 py-1 text-[10px] uppercase tracking-[0.14em] text-text-muted hover:text-text-primary"
                  onClick={() => setShowThread((v) => !v)}
                >
                  {showThread ? 'Verlauf ausblenden' : 'Verlauf anzeigen'}
                </button>
              </div>
            )}
          </div>

          {!selectedMessageId && <p className="mt-3 text-sm text-text-muted">Bitte eine E-Mail aus der Liste wählen.</p>}
          {selectedMessageId && messageDetailQuery.isLoading && <p className="mt-3 text-sm text-text-muted">Mail wird geladen…</p>}
          {detailNotice && (
            <div className={`mt-3 rounded border px-3 py-2 text-xs ${detailError ? 'border-danger/50 bg-danger/10 text-danger' : 'border-border-glow/50 bg-bg-base/20 text-text-muted'}`}>
              {detailNotice}
            </div>
          )}

          {detail && (
            <div className="mt-3 max-h-[62vh] overflow-auto space-y-4 text-xs">
              <div>
                <h2 className="text-sm text-text-primary">{detail.subject || '—'}</h2>
                <p className="mt-2 text-text-primary">
                  <span className="text-text-muted">Von: </span>
                  {formatSender(detail.sender_name, detail.sender_email)}
                </p>
                <p className="mt-1 text-text-muted">
                  {formatDate(detail.message_date)} · {detail.folder_path || '—'} · {detail.direction || '—'}
                </p>
                <p className="mt-1 text-text-muted">
                  {detail.classification_type || '—'} · {detail.entity_kind || '—'} · {detail.processing_state}
                </p>
              </div>

              <div className="rounded border border-border-glow/40 bg-bg-base/20 p-3">
                <p className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Nachrichtentext</p>
                <MailBodyView
                  body_html={detail.body_html}
                  body_text={detail.body_text}
                  plainClassName="mt-2 text-sm"
                  className="mt-2"
                  iframeMinHeight={200}
                  iframeMaxHeight={480}
                />
              </div>

              {!!detail.attachments?.length && (
                <div>
                  <p className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Anhänge</p>
                  <ul className="mt-2 space-y-2">
                    {detail.attachments.map((att) => (
                      <li key={att.id} className="rounded border border-border-glow/30 p-2">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <button
                            type="button"
                            className="text-left text-text-primary hover:underline"
                            onClick={() => setViewerAttachment(att)}
                          >
                            {att.attachment_name} {att.size_bytes ? `(${Math.round(att.size_bytes / 1024)} KB)` : ''}
                          </button>
                          <button
                            type="button"
                            className="rounded border border-border-glow/60 px-2 py-1 text-[10px] uppercase tracking-[0.14em] text-text-muted hover:text-text-primary"
                            onClick={() => downloadAttachment(att)}
                          >
                            Download
                          </button>
                        </div>
                        <p className="mt-1 text-[10px] text-text-muted">
                          {att.classification_type || '—'}
                          {att.storage_data_table ? ` · ${att.storage_data_table}` : ''}
                          {att.viewer_kind ? ` · ${att.viewer_kind}` : ''}
                        </p>
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {!!detail.matches?.length && (
                <div>
                  <p className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Match</p>
                  <ul className="mt-2 space-y-1 text-text-muted">
                    {detail.matches.map((match) => (
                      <li key={match.id}>
                        {match.entity_type}: {match.entity_id || '—'}
                        {match.is_primary ? ' (primär)' : ''}
                        {match.confidence != null ? ` · ${Math.round(match.confidence * 100)}%` : ''}
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {showThread && (
                <div className="rounded border border-border-glow/30 bg-bg-base/10 p-3">
                  <p className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Verlauf</p>
                  {threadDetailQuery.isLoading && <p className="mt-2 text-text-muted">Verlauf wird geladen…</p>}
                  {(threadDetailQuery.data?.messages || []).map((message) => (
                    <article key={message.id} className="mt-2 rounded border border-border-glow/30 p-2">
                      <p className="text-text-primary">{clip(message.subject, 100)}</p>
                      <p className="text-text-muted">{formatSender(message.sender_name, message.sender_email)}</p>
                      <p className="text-text-muted">{formatDate(message.message_date)}</p>
                    </article>
                  ))}
                  {!threadDetailQuery.isLoading && !(threadDetailQuery.data?.messages || []).length && (
                    <p className="mt-2 text-text-muted">Kein Verlauf gefunden.</p>
                  )}
                </div>
              )}
            </div>
          )}
        </div>
      </section>

      {viewerAttachment && selectedMessageId && (
        <MailboxAttachmentViewer
          attachment={viewerAttachment}
          emailId={selectedMessageId}
          onClose={() => setViewerAttachment(null)}
        />
      )}

      {composeOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4">
          <section className="askb-card w-full max-w-3xl p-5" onClick={(e) => e.stopPropagation()}>
            <p className="text-xs uppercase tracking-[0.24em] text-text-muted">
              {composeMode === 'reply' ? 'Antwort verfassen' : 'Neue E-Mail'}
            </p>
            <div className="mt-3 grid gap-3 md:grid-cols-2">
              {composeMode === 'new' && (
                <>
                  <label className="md:col-span-2 flex flex-col gap-1">
                    <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">An</span>
                    <input className="askb-input" value={composeForm.to} onChange={(e) => setComposeForm((p) => ({ ...p, to: e.target.value }))} />
                  </label>
                  <label className="md:col-span-2 flex flex-col gap-1">
                    <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Cc</span>
                    <input className="askb-input" value={composeForm.cc} onChange={(e) => setComposeForm((p) => ({ ...p, cc: e.target.value }))} />
                  </label>
                  <label className="md:col-span-2 flex flex-col gap-1">
                    <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Betreff</span>
                    <input className="askb-input" value={composeForm.subject} onChange={(e) => setComposeForm((p) => ({ ...p, subject: e.target.value }))} />
                  </label>
                </>
              )}
              <label className="md:col-span-2 flex flex-col gap-1">
                <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Dokumenttyp (optional)</span>
                <select className="askb-input" value={composeForm.document_type_code} onChange={(e) => setComposeForm((p) => ({ ...p, document_type_code: e.target.value }))}>
                  <option value="">Keine Klassifizierung</option>
                  {composeTypeOptions.map((opt) => (
                    <option key={opt.value} value={opt.value}>{opt.label}</option>
                  ))}
                </select>
              </label>
              <label className="md:col-span-2 flex flex-col gap-1">
                <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Nachricht</span>
                <textarea className="askb-input min-h-[160px]" value={composeForm.body_text} onChange={(e) => setComposeForm((p) => ({ ...p, body_text: e.target.value }))} />
              </label>
            </div>

            <div
              className={`mt-4 rounded border border-dashed p-6 text-center text-xs ${dragActive ? 'border-accent-soft bg-accent-soft/10' : 'border-border-glow/50 text-text-muted'}`}
              onDragOver={(e) => { e.preventDefault(); setDragActive(true) }}
              onDragLeave={() => setDragActive(false)}
              onDrop={(e) => {
                e.preventDefault()
                setDragActive(false)
                handleDropFiles(Array.from(e.dataTransfer.files || []))
              }}
            >
              <p>Anhänge optional — per Drag & Drop hier ablegen</p>
              <label className="mt-2 inline-block cursor-pointer rounded border border-border-glow/60 px-3 py-1 text-[10px] uppercase tracking-[0.14em]">
                Datei wählen
                <input type="file" className="hidden" multiple onChange={(e) => handleDropFiles(Array.from(e.target.files || []))} />
              </label>
            </div>

            {!!composeUploads.length && (
              <ul className="mt-3 space-y-1 text-xs text-text-primary">
                {composeUploads.map((upload) => (
                  <li key={upload.upload_id} className="flex items-center justify-between gap-2">
                    <span>{upload.filename}</span>
                    <button type="button" className="text-text-muted hover:text-danger" onClick={() => setComposeUploads((prev) => prev.filter((u) => u.upload_id !== upload.upload_id))}>
                      Entfernen
                    </button>
                  </li>
                ))}
              </ul>
            )}

            {composeNotice && <p className="mt-3 text-xs text-text-muted">{composeNotice}</p>}

            <div className="mt-4 flex gap-2">
              <button
                type="button"
                className="askb-button-primary px-4 py-2 text-xs uppercase tracking-[0.18em]"
                disabled={sendMutation.isPending || replyMutation.isPending || uploadMutation.isPending || !composeForm.body_text.trim() || (composeMode === 'new' && (!composeForm.to.trim() || !composeForm.subject.trim()))}
                onClick={submitCompose}
              >
                Senden
              </button>
              <button type="button" className="rounded border border-border-glow/60 px-4 py-2 text-xs uppercase tracking-[0.18em] text-text-muted" onClick={() => setComposeOpen(false)}>
                Abbrechen
              </button>
            </div>
          </section>
        </div>
      )}
    </div>
  )
}
