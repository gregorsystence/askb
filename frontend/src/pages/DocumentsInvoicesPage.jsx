import { Fragment, useCallback, useEffect, useMemo, useState } from 'react'
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { invoicesApi, mandantsApi } from '../lib/api'
import { ReclassifyDialog } from '../tools/reclassify/ReclassifyDialog'
import { EmailLink } from '../components/EmailLink'
import { formatMoneyDE, parseMoneyDE } from '../lib/currencyFormat'
import { InlineEditField, createFieldParsers, useInlineFieldEdit } from '../features/inline-edit'
import { DocumentViewSwitcher, looksPolishOriginal } from '../features/document-viewer/DocumentViewSwitcher'

const MANDANT_STORAGE_KEY = 'askb.invoices.mandantId'

const SENDER_TYPE_LABELS = {
  subunternehmer: 'Subunternehmer',
  lieferant: 'Lieferant',
  mandant: 'Mandant',
  kunde: 'Kunde',
}

const INVOICE_TYPE_LABELS = {
  incoming: 'Eingang',
  outgoing: 'Ausgang',
}

function clip(value, max = 52) {
  const text = String(value || '').trim()
  if (!text) return '—'
  if (text.length <= max) return text
  return `${text.slice(0, max)}…`
}

function readableError(err) {
  const detail = err?.response?.data?.detail
  if (detail === 'Not Found') return 'API-Route nicht erreichbar — bitte Seite neu laden'
  if (Array.isArray(detail)) {
    return detail.map((x) => x?.msg || JSON.stringify(x)).join(' | ')
  }
  if (detail && typeof detail === 'object') {
    if (detail.code === 'invoice_validation_error' && detail.fields) {
      return Object.entries(detail.fields)
        .map(([k, v]) => `${k}: ${v}`)
        .join(' | ')
    }
    return JSON.stringify(detail)
  }
  if (detail) return String(detail)
  return err?.message || 'unbekannt'
}

function invoiceFilePhysicallyOk(row) {
  if (row?.file_exists === true) return true
  return String(row?.file_status || '').trim() === 'ok'
}

function buildMonthOptions() {
  const options = [{ value: '', label: 'Alle Monate' }]
  const now = new Date()
  for (let i = 0; i < 24; i += 1) {
    const d = new Date(now.getFullYear(), now.getMonth() - i, 1)
    const value = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`
    const label = d.toLocaleDateString('de-DE', { month: 'long', year: '2-digit' })
    options.push({ value, label: label.charAt(0).toUpperCase() + label.slice(1) })
  }
  return options
}

function exportCsv(rows, mandantName) {
  const header = ['Rechnungsnr', 'Datum', 'Datei', 'Absender', 'Empfänger/Mandant', 'Typ', 'Netto', 'Brutto']
  const lines = [header.join(';')]
  for (const row of rows) {
    lines.push(
      [
        row.invoice_nr || '',
        row.invoice_date || '',
        row.document_stored_name || row.document_file_name || '',
        row.sender_company || row.sender_name || '',
        row.recipient_company || row.mandant_name || '',
        SENDER_TYPE_LABELS[row.sender_type] || row.sender_type || '',
        row.value_net_euro ?? '',
        row.value_gross_euro ?? '',
      ]
        .map((v) => `"${String(v).replace(/"/g, '""')}"`)
        .join(';'),
    )
  }
  const blob = new Blob([`\uFEFF${lines.join('\n')}`], { type: 'text/csv;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `rechnungen_${mandantName || 'alle'}_${new Date().toISOString().slice(0, 10)}.csv`
  anchor.click()
  URL.revokeObjectURL(url)
}

function moneyColumnLabel(base, currency = 'EUR') {
  const code = String(currency || 'EUR').toUpperCase()
  return `${base} ${code}`
}

function InvoiceRowActionsBar({ row, onReclassify, onRemoveFromList, onRemoveComplete, onToggleIncorrect, pending }) {
  const actions = [
    {
      id: 'reclassify',
      label: 'Reklass.',
      className: 'border-accent-soft/60 text-text-primary hover:bg-accent-soft/10',
      onClick: onReclassify,
    },
    {
      id: 'toggle_correct',
      label: row.invoice_correct === false ? 'Als korrekt' : 'Als fehlerhaft',
      className: 'border-warning/50 text-warning hover:bg-warning/10',
      onClick: onToggleIncorrect || (() => {}),
    },
    {
      id: 'db_only',
      label: 'Aus Liste',
      className: 'border-border-glow/60 text-text-muted hover:text-text-primary',
      onClick: onRemoveFromList,
    },
    {
      id: 'full',
      label: 'Komplett',
      className: 'border-danger/50 text-danger hover:bg-danger/10',
      onClick: onRemoveComplete,
    },
  ]

  return (
    <div className="rounded border border-border-glow/40 bg-bg-base/40 p-4">
      <div className="flex flex-wrap justify-end gap-2">
        {actions.map((action) => (
          <button
            key={action.id}
            type="button"
            disabled={pending}
            className={`rounded border px-2 py-1 text-[10px] uppercase tracking-[0.14em] ${action.className}`}
            onClick={(event) => {
              event.stopPropagation()
              action.onClick(row)
            }}
          >
            {action.label}
          </button>
        ))}
      </div>
    </div>
  )
}

function InvoiceRowViewer({ row }) {
  const loadBlob = useCallback((invoiceId) => invoicesApi.invoiceFileBlob(invoiceId), [])
  const germanText = row.invoice_text_german || row.invoices_text_original || ''
  const polishText = row.invoices_text_original || ''
  const showPolish = looksPolishOriginal(polishText) && polishText.trim() !== germanText.trim()
  return (
    <DocumentViewSwitcher
      doc={row}
      fileBlobLoader={loadBlob}
      germanText={germanText}
      polishText={polishText}
      showPolish={showPolish}
      minContentHeight={900}
      textRows={36}
    />
  )
}

const INVOICE_FIELD_PARSERS = createFieldParsers({
  booleanFields: ['tax_exchange'],
  moneyFields: ['value_net_euro', 'value_vat_euro', 'value_gross_euro'],
  parseMoney: parseMoneyDE,
})

export function DocumentsInvoicesPage() {
  const qc = useQueryClient()
  const monthOptions = useMemo(() => buildMonthOptions(), [])
  const [q, setQ] = useState('')
  const [senderType, setSenderType] = useState('')
  const [invoiceMonth, setInvoiceMonth] = useState('')
  const [senderFirstname, setSenderFirstname] = useState('')
  const [senderLastname, setSenderLastname] = useState('')
  const [invoiceCorrectFilter, setInvoiceCorrectFilter] = useState('')
  const [mandantId, setMandantId] = useState(() => sessionStorage.getItem(MANDANT_STORAGE_KEY) ?? '')
  const [mandantHydrated, setMandantHydrated] = useState(false)
  const [expandedRowId, setExpandedRowId] = useState(null)
  const [consistencyReport, setConsistencyReport] = useState(null)
  const [consistencyError, setConsistencyError] = useState('')
  const [reclassifyRow, setReclassifyRow] = useState(null)

  const mandantsQuery = useQuery({
    queryKey: ['mandants-for-invoices'],
    queryFn: () => mandantsApi.list({}),
  })
  const mandants = useMemo(
    () => (mandantsQuery.data || []).filter((m) => m.status === 'active'),
    [mandantsQuery.data],
  )

  useEffect(() => {
    if (!mandants.length || mandantHydrated) return
    const stored = sessionStorage.getItem(MANDANT_STORAGE_KEY)
    setMandantId(stored ?? '')
    setMandantHydrated(true)
  }, [mandants.length, mandantHydrated])

  useEffect(() => {
    if (!mandantHydrated) return
    sessionStorage.setItem(MANDANT_STORAGE_KEY, mandantId)
  }, [mandantId, mandantHydrated])

  const selectedMandant = mandants.find((m) => String(m.id) === String(mandantId)) || null

  const invoicesQuery = useQuery({
    queryKey: ['documents-invoices-list', mandantId, senderType, invoiceMonth, senderFirstname, senderLastname, invoiceCorrectFilter],
    queryFn: () =>
      invoicesApi.list({
        limit: 1000,
        mandant_id: mandantId || undefined,
        sender_type: senderType || undefined,
        invoice_month: invoiceMonth || undefined,
        sender_firstname: senderFirstname || undefined,
        sender_lastname: senderLastname || undefined,
        invoice_correct: invoiceCorrectFilter === '' ? undefined : invoiceCorrectFilter === 'true',
      }),
    enabled: mandantHydrated && (Boolean(mandantId) || mandantsQuery.isSuccess),
    placeholderData: keepPreviousData,
    refetchOnWindowFocus: true,
    staleTime: 30_000,
  })

  const initialListLoad = invoicesQuery.isLoading && !invoicesQuery.data

  const saveFieldMutation = useMutation({
    mutationFn: ({ row, payload }) => invoicesApi.updateById(row.id, payload),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['documents-invoices-list'] })
    },
  })

  const inlineEdit = useInlineFieldEdit({
    parsers: INVOICE_FIELD_PARSERS,
    formatError: readableError,
    onSave: async ({ recordId, field, value }) => {
      saveFieldMutation.reset()
      await saveFieldMutation.mutateAsync({
        row: { id: recordId },
        payload: { [field]: value, manual_override: true },
      })
    },
  })

  const deleteMutation = useMutation({
    mutationFn: ({ row, mode }) => invoicesApi.deleteById(row.id, { mode }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['documents-invoices-list'] })
      setExpandedRowId(null)
    },
  })

  const patchCorrectMutation = useMutation({
    mutationFn: ({ row, invoice_correct }) =>
      invoicesApi.patchInvoiceCorrect(row.id, {
        invoice_correct,
        invoice_correct_reason: invoice_correct ? 'manual_override' : 'manual',
        invoice_correct_source: 'manual',
      }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['documents-invoices-list'] }),
  })

  const consistencyMutation = useMutation({
    mutationFn: () => invoicesApi.consistency({ sample_limit: 200, verify_hash: false }),
    onSuccess: (data) => {
      setConsistencyReport(data)
      setConsistencyError('')
    },
    onError: (err) => {
      setConsistencyError(readableError(err))
    },
  })

  const rows = useMemo(() => {
    const all = invoicesQuery.data || []
    const needle = q.trim().toLowerCase()
    return all.filter((row) => {
      if (!needle) return true
      const hay = [
        row.invoice_nr,
        row.sender_name,
        row.sender_firstname,
        row.sender_company,
        row.sender_email,
        row.recipient_company,
        row.document_file_name,
      ]
        .map((v) => String(v || '').toLowerCase())
        .join(' ')
      return hay.includes(needle)
    })
  }, [invoicesQuery.data, q])

  const effectiveExpandedRowId = expandedRowId && rows.some((row) => row.id === expandedRowId) ? expandedRowId : null

  function renderInvoiceField(row, fieldDef) {
    const { key: field, label, readOnly = false } = fieldDef
    const currency = row.currency || 'EUR'
    const isMoney = INVOICE_FIELD_PARSERS.moneyFields.has(field)
    return (
      <InlineEditField
        key={field}
        editor={inlineEdit}
        recordId={row.id}
        field={field}
        label={label}
        value={row[field]}
        readOnly={readOnly}
        formatDisplay={
          field === 'invoice_type'
            ? (raw) => INVOICE_TYPE_LABELS[raw] || raw || '—'
            : isMoney
              ? (raw) => (raw == null || raw === '' ? '—' : formatMoneyDE(raw, currency))
              : undefined
        }
        renderDisplay={
          field === 'sender_email'
            ? (raw) => <EmailLink email={raw} className="text-sm" />
            : undefined
        }
      />
    )
  }

  return (
    <div className="flex flex-col gap-6">
      <header>
        <p className="text-xs uppercase tracking-[0.32em] text-text-muted">Dokumente</p>
        <h1 className="mt-2 font-display text-3xl tracking-[0.16em] uppercase">Rechnungen</h1>
        <p className="mt-2 text-sm text-text-muted">
          Rechnungsliste gefiltert nach Mandant — Metadaten aus documents_invoices.
        </p>
      </header>

      <section className="askb-card p-5">
        <div className="grid gap-3 md:grid-cols-6">
          <label className="flex flex-col gap-1 md:col-span-2">
            <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Mandant</span>
            <select
              className="askb-input"
              value={mandantId}
              onChange={(event) => setMandantId(event.target.value)}
            >
              <option value="">Alle Mandanten</option>
              {mandants.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.company_name}
                </option>
              ))}
            </select>
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Monat</span>
            <select className="askb-input" value={invoiceMonth} onChange={(event) => setInvoiceMonth(event.target.value)}>
              {monthOptions.map((opt) => (
                <option key={opt.value || 'all'} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Typ</span>
            <select className="askb-input" value={senderType} onChange={(event) => setSenderType(event.target.value)}>
              <option value="">Alle</option>
              <option value="subunternehmer">Subunternehmer</option>
              <option value="lieferant">Lieferant</option>
              <option value="mandant">Mandant (gesendet)</option>
            </select>
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Korrektheit</span>
            <select
              className="askb-input"
              value={invoiceCorrectFilter}
              onChange={(event) => setInvoiceCorrectFilter(event.target.value)}
            >
              <option value="">Alle</option>
              <option value="true">Nur korrekte</option>
              <option value="false">Nur fehlerhafte</option>
            </select>
          </label>
          <label className="flex flex-col gap-1 md:col-span-2">
            <span className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Suche</span>
            <input
              className="askb-input"
              value={q}
              onChange={(event) => setQ(event.target.value)}
              placeholder="Rechnungsnr, Absender, E-Mail …"
            />
          </label>
        </div>

        <div className="mt-3 text-xs text-text-muted">
          Treffer: <span className="text-text-primary">{rows.length}</span> / Gesamt:{' '}
          <span className="text-text-primary">{(invoicesQuery.data || []).length}</span>
          {selectedMandant && (
            <>
              {' '}
              · Mandant: <span className="text-text-primary">{selectedMandant.company_name}</span>
            </>
          )}
        </div>
        <div className="mt-3 flex flex-wrap gap-2">
          <button
            type="button"
            className="rounded border border-accent-soft/60 px-3 py-2 text-xs uppercase tracking-[0.14em] text-text-primary hover:bg-accent-soft/10"
            onClick={() => exportCsv(rows, selectedMandant?.company_name)}
            disabled={!rows.length}
          >
            CSV Export
          </button>
          <button
            type="button"
            className="rounded border border-border-glow/60 px-3 py-2 text-xs uppercase tracking-[0.14em] text-text-muted hover:text-text-primary"
            onClick={() => consistencyMutation.mutate()}
            disabled={consistencyMutation.isPending}
          >
            {consistencyMutation.isPending ? 'Prüfe…' : 'DB/FS prüfen'}
          </button>
        </div>
        {!!consistencyError && <p className="mt-2 text-xs text-danger">Prüfung fehlgeschlagen: {consistencyError}</p>}
      </section>

      <section className="askb-card p-4">
        <p className="text-xs uppercase tracking-[0.2em] text-text-muted">Rechnungsliste (Quelle: documents_invoices)</p>
        {initialListLoad && <p className="mt-3 text-sm text-text-muted">Lade Rechnungen…</p>}
        {invoicesQuery.isError && <p className="mt-3 text-sm text-danger">Fehler beim Laden: {readableError(invoicesQuery.error)}</p>}
        {!initialListLoad && !invoicesQuery.isError && (
          <div
            className={`mt-3 overflow-x-auto rounded border border-border-glow/40 transition-opacity duration-150 ${
              invoicesQuery.isFetching ? 'opacity-80' : 'opacity-100'
            }`}
          >
            <table className="w-full min-w-[1320px] text-xs">
              <thead className="bg-bg-elevated/95 text-left text-text-muted">
                <tr>
                  <th className="px-2 py-2">Rechnungsnr</th>
                  <th className="px-2 py-2">Datum</th>
                  <th className="px-2 py-2">Datei</th>
                  <th className="px-2 py-2">Absender</th>
                  <th className="px-2 py-2">Empfänger/Mandant</th>
                  <th className="px-2 py-2">Richtung</th>
                  <th className="px-2 py-2">Absender-Typ</th>
                  <th className="px-2 py-2">Netto</th>
                  <th className="px-2 py-2">Brutto</th>
                  <th className="px-2 py-2">Status</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => {
                  const isExpanded = effectiveExpandedRowId === row.id
                  return (
                    <Fragment key={row.id}>
                      <tr
                        className={`cursor-pointer border-t border-border-glow/30 ${isExpanded ? 'bg-accent/10' : 'hover:bg-bg-base/30'}`}
                        onClick={() => {
                          inlineEdit.resetAllFields()
                          setExpandedRowId((prev) => (prev === row.id ? null : row.id))
                        }}
                      >
                        <td className="px-2 py-2 text-text-primary">{clip(row.invoice_nr, 24)}</td>
                        <td className="px-2 py-2 text-text-muted">{row.invoice_date || '—'}</td>
                        <td className="px-2 py-2 text-text-muted">
                          <div className="flex items-center gap-1">
                            <span>{clip(row.document_stored_name || row.display_filename || row.document_file_name, 28)}</span>
                            <span
                              className={`rounded px-1 py-0.5 text-[9px] uppercase tracking-[0.1em] ${
                                invoiceFilePhysicallyOk(row) ? 'text-emerald-400' : 'text-danger'
                              }`}
                            >
                              {invoiceFilePhysicallyOk(row) ? 'OK' : 'Fehlt'}
                            </span>
                          </div>
                        </td>
                        <td className="px-2 py-2 text-text-primary">{clip(row.sender_company || row.sender_name, 30)}</td>
                        <td className="px-2 py-2 text-text-muted">{clip(row.mandant_name || row.recipient_company, 32)}</td>
                        <td className="px-2 py-2 text-text-muted">
                          {INVOICE_TYPE_LABELS[row.invoice_type] || row.invoice_type || '—'}
                        </td>
                        <td className="px-2 py-2 text-text-muted">{SENDER_TYPE_LABELS[row.sender_type] || row.sender_type || '—'}</td>
                        <td className="px-2 py-2 text-text-primary">{formatMoneyDE(row.value_net_euro, row.currency || 'EUR')}</td>
                        <td className="px-2 py-2 text-text-primary">{formatMoneyDE(row.value_gross_euro, row.currency || 'EUR')}</td>
                        <td className="px-2 py-2">
                          <span className={row.invoice_correct === false ? 'text-danger' : 'text-emerald-400'}>
                            {row.invoice_correct === false ? 'Fehlerhaft' : 'OK'}
                          </span>
                        </td>
                      </tr>
                      {isExpanded && (
                        <tr className="border-t border-border-glow/30 bg-bg-base/20">
                          <td colSpan={10} className="px-3 py-3">
                            <div className="grid gap-3 xl:grid-cols-[52%_48%]">
                              <div className="rounded border border-border-glow/40 bg-bg-base/30 p-3">
                                <p className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Dokumentenviewer</p>
                                <div className="mt-2 overflow-hidden rounded border border-border-glow/30">
                                  <InvoiceRowViewer row={row} />
                                </div>
                              </div>
                              <div className="rounded border border-border-glow/40 bg-bg-base/30 p-3">
                                <InvoiceRowActionsBar
                                  row={row}
                                  pending={deleteMutation.isPending}
                                  onReclassify={() => setReclassifyRow(row)}
                                  onToggleIncorrect={() =>
                                    patchCorrectMutation.mutate({
                                      row,
                                      invoice_correct: row.invoice_correct === false,
                                    })
                                  }
                                  onRemoveFromList={() => {
                                    if (
                                      window.confirm(
                                        'Rechnung aus der Liste entfernen? Die PDF-Datei bleibt auf dem Server erhalten.',
                                      )
                                    ) {
                                      deleteMutation.mutate({ row, mode: 'db_only' })
                                    }
                                  }}
                                  onRemoveComplete={() => {
                                    if (
                                      window.confirm(
                                        'Rechnung, verknüpfte Mail-Einträge und PDF vollständig entfernen (PDF nur wenn nicht geteilt)? Danach kann die Mail neu importiert werden.',
                                      )
                                    ) {
                                      deleteMutation.mutate({ row, mode: 'full' })
                                    }
                                  }}
                                />
                                <p className="mt-3 text-[10px] uppercase tracking-[0.16em] text-text-muted">Rechnungswerte</p>
                                <div className="mt-2 grid gap-2 md:grid-cols-2">
                                  {buildEditableFields(row).map((field) => renderInvoiceField(row, field))}
                                </div>
                              </div>
                            </div>
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <ReclassifyDialog
        open={Boolean(reclassifyRow)}
        onClose={() => setReclassifyRow(null)}
        title="Rechnung rekklassifizieren"
        subtitle={
          reclassifyRow
            ? `${reclassifyRow.invoice_nr || '—'} · ${reclassifyRow.sender_company || reclassifyRow.sender_name || 'Absender'}`
            : ''
        }
        scope="committed-document"
        targetId={reclassifyRow?.id || ''}
        initialDocumentTypeCode={
          reclassifyRow?.sender_type === 'subunternehmer'
            ? 'subcontractor_invoice'
            : reclassifyRow?.sender_type === 'lieferant'
              ? 'supplier_invoice'
              : 'supplier_invoice'
        }
        initialEntityKind={reclassifyRow?.sender_type || 'unknown'}
        initialPrematchEntityId={reclassifyRow?.sender_reference_id || ''}
        initialPrematchLabel={reclassifyRow?.sender_company || reclassifyRow?.sender_name || ''}
        onApplied={() => qc.invalidateQueries({ queryKey: ['documents-invoices-list'] })}
      />
    </div>
  )
}

function buildEditableFields(row) {
  const cur = row?.currency || 'EUR'
  const mandantLocked = Boolean(row?.mandant_id)
  return [
    { key: 'invoice_nr', label: 'Rechnungsnummer' },
    { key: 'invoice_date', label: 'Rechnungsdatum' },
    { key: 'invoice_type', label: 'Richtung', readOnly: true },
    { key: 'document_stored_name', label: 'Speicherdateiname', readOnly: true },
    { key: 'document_file_name', label: 'Upload-Dateiname', readOnly: true },
    { key: 'mandant_name', label: 'Mandant', readOnly: true },
    { key: 'currency', label: 'Währung', readOnly: true },
    { key: 'sender_type', label: 'Absendertyp' },
    { key: 'sender_firstname', label: 'Absender Vorname' },
    { key: 'sender_name', label: 'Absender Nachname' },
    { key: 'sender_company', label: 'Absender Firma' },
    { key: 'sender_email', label: 'Absender E-Mail' },
    { key: 'sender_street', label: 'Absender Straße' },
    { key: 'sender_hausnr', label: 'Absender Hausnr.' },
    { key: 'sender_plz', label: 'Absender PLZ' },
    { key: 'sender_city', label: 'Absender Ort' },
    { key: 'sender_country', label: 'Absender Land' },
    { key: 'recipient_company', label: mandantLocked ? 'Empfänger Firma (Mandant)' : 'Empfänger Firma', readOnly: mandantLocked },
    { key: 'recipient_firstname', label: 'Empfänger Vorname', readOnly: mandantLocked },
    { key: 'recipient_name', label: 'Empfänger Nachname', readOnly: mandantLocked },
    { key: 'recipient_street', label: 'Empfänger Straße', readOnly: mandantLocked },
    { key: 'recipient_hausnr', label: 'Empfänger Hausnr.', readOnly: mandantLocked },
    { key: 'recipient_plz', label: 'Empfänger PLZ', readOnly: mandantLocked },
    { key: 'recipient_city', label: 'Empfänger Ort', readOnly: mandantLocked },
    { key: 'recipient_country', label: 'Empfänger Land', readOnly: mandantLocked },
    { key: 'value_net_euro', label: `Netto ${cur}` },
    { key: 'value_vat_euro', label: `USt ${cur}` },
    { key: 'value_vat_percent', label: 'USt %' },
    { key: 'value_gross_euro', label: `Brutto ${cur}` },
    { key: 'tax_exchange', label: 'Reverse Charge (true/false)' },
  ]
}
