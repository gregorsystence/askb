import { useEffect, useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { contractorsApi, documentsApi, importApi } from '../../lib/api'
import { ContractorEditDrawer } from '../contractor/ContractorEditDrawer'
import { DocumentFormRenderer } from '../../features/document-forms/DocumentFormRenderer'
import { subscheinFormModule } from '../../forms/schein_form'
import { MatchTrafficLight } from '../mailstage/MatchTrafficLight'

function groupCandidates(candidates) {
  const groups = new Map()
  const solos = []
  for (const c of candidates) {
    const gid = c.raw_payload?.page_group_id
    if (gid) {
      const arr = groups.get(gid) || []
      arr.push(c)
      groups.set(gid, arr)
    } else {
      solos.push(c)
    }
  }
  const groupedArr = Array.from(groups.entries()).map(([gid, items]) => ({
    page_group_id: gid,
    items: items
      .slice()
      .sort(
        (a, b) =>
          (a.raw_payload?.page_index ?? 0) - (b.raw_payload?.page_index ?? 0),
      ),
  }))
  return { groups: groupedArr, solos }
}

function documentStorageTable(row) {
  return String(row?.storage_data_table || row?.storage_target_table || 'documents').toLowerCase()
}

/** SharePoint-Scheineimport: alle DB-Typen mit storage_data_table=documents. */
function scheineSelectDocumentTypes(allTypes) {
  return (allTypes || [])
    .filter((row) => documentStorageTable(row) === 'documents')
    .slice()
    .sort((a, b) =>
      String(a.label_de || a.code).localeCompare(String(b.label_de || b.code), 'de'),
    )
}

function pickBestDerivedContact(candidates) {
  let best = -Infinity
  let agg = null
  for (const c of candidates || []) {
    const ex = c.extracted || {}
    const dc = ex.derived_contact
    if (!dc || typeof dc !== 'object' || Object.keys(dc).length === 0) continue
    const conf = typeof ex.confidence === 'number' ? ex.confidence : 0
    if (conf >= best) {
      best = conf
      agg = dc
    }
  }
  return agg
}

export function ContractorReviewBoard({
  jobId,
  contractorId,
  contractorName,
  candidates,
  onMutated,
  onCommit,
  canCommit,
}) {
  const qc = useQueryClient()
  const [selected, setSelected] = useState(new Set())
  const [feedback, setFeedback] = useState('')
  const [editDrawerOpen, setEditDrawerOpen] = useState(false)
  const [deleteTarget, setDeleteTarget] = useState(null)
  const { groups, solos } = useMemo(
    () => groupCandidates(candidates || []),
    [candidates],
  )

  const derivedAgg = useMemo(() => pickBestDerivedContact(candidates), [candidates])
  const aggAddr = derivedAgg?.address || {}

  const [useStreet, setUseStreet] = useState(false)
  const [useHouse, setUseHouse] = useState(false)
  const [usePostal, setUsePostal] = useState(false)
  const [useCity, setUseCity] = useState(false)
  const [useCountry, setUseCountry] = useState(false)
  const [usePhone, setUsePhone] = useState(false)
  const [useEmail, setUseEmail] = useState(false)
  const [useNip, setUseNip] = useState(false)
  const [overwriteDerived, setOverwriteDerived] = useState(false)

  useEffect(() => {
    if (!derivedAgg) {
      setUseStreet(false)
      setUseHouse(false)
      setUsePostal(false)
      setUseCity(false)
      setUseCountry(false)
      setUsePhone(false)
      setUseEmail(false)
      setUseNip(false)
      return
    }
    const a = derivedAgg.address || {}
    setUseStreet(Boolean(a.street))
    setUseHouse(Boolean(a.house_number))
    setUsePostal(Boolean(a.postal_code))
    setUseCity(Boolean(a.city))
    setUseCountry(Boolean(a.country))
    setUsePhone(Boolean(derivedAgg.phone))
    setUseEmail(Boolean(derivedAgg.email))
    setUseNip(Boolean(derivedAgg.tax_id_pl_nip))
  }, [derivedAgg])

  const docTypesQuery = useQuery({
    queryKey: ['document-types'],
    queryFn: documentsApi.documentTypes,
    staleTime: 60_000,
  })
  const scheineDocTypes = useMemo(
    () => scheineSelectDocumentTypes(docTypesQuery.data || []),
    [docTypesQuery.data],
  )
  const docTypeLabelByCode = useMemo(() => {
    const m = new Map()
    for (const t of scheineDocTypes) m.set(t.code, t.label_de)
    return m
  }, [scheineDocTypes])

  const validateMutation = useMutation({
    mutationFn: ({ id, payload }) => importApi.patchCandidate(id, payload),
    onSuccess: () => {
      setFeedback('Kandidat aktualisiert.')
      onMutated?.()
    },
    onError: (err) =>
      setFeedback(
        `Fehler: ${err?.response?.data?.detail?.detail || err?.message || 'unbekannt'}`,
      ),
  })

  const rejectMutation = useMutation({
    mutationFn: (id) => importApi.patchCandidate(id, { review_status: 'rejected' }),
    onSuccess: () => {
      setFeedback('Kandidat abgelehnt (Commit ausgeschlossen).')
      onMutated?.()
    },
    onError: (err) =>
      setFeedback(
        `Ablehnen fehlgeschlagen: ${err?.response?.data?.detail?.detail || err?.message || '…'}`,
      ),
  })

  const deleteMutation = useMutation({
    mutationFn: (id) => importApi.deleteCandidate(jobId, id),
    onSuccess: () => {
      setFeedback('Kandidat geloescht.')
      onMutated?.()
    },
    onError: (err) =>
      setFeedback(
        `Loeschen fehlgeschlagen: ${err?.response?.data?.detail?.detail || err?.message || '…'}`,
      ),
  })

  const applyDerivedMutation = useMutation({
    mutationFn: (body) => contractorsApi.applyDerived(contractorId, body),
    onSuccess: () => {
      setFeedback('Ausgewaehlte Stammdaten auf Contractor uebernommen.')
      qc.invalidateQueries({ queryKey: ['contractors-list'] })
      onMutated?.()
    },
    onError: (err) =>
      setFeedback(
        `Uebernehmen fehlgeschlagen: ${err?.response?.data?.detail?.detail || err?.message || '…'}`,
      ),
  })

  function buildApplyDerivedBody() {
    const body = { overwrite: overwriteDerived }
    if (useStreet || useHouse || usePostal || useCity || useCountry) {
      body.address = {}
      if (useStreet && aggAddr.street) body.address.street = aggAddr.street
      if (useHouse && aggAddr.house_number) body.address.house_number = aggAddr.house_number
      if (usePostal && aggAddr.postal_code) body.address.postal_code = aggAddr.postal_code
      if (useCity && aggAddr.city) body.address.city = aggAddr.city
      if (useCountry && aggAddr.country) body.address.country = aggAddr.country
      if (!Object.keys(body.address).length) delete body.address
    }
    if (usePhone && derivedAgg.phone) body.phone = derivedAgg.phone
    if (useEmail && derivedAgg.email) body.email = derivedAgg.email
    if (useNip && derivedAgg.tax_id_pl_nip) body.tax_id_pl_nip = derivedAgg.tax_id_pl_nip
    return body
  }

  const mergeMutation = useMutation({
    mutationFn: (ids) => importApi.mergeCandidates(jobId, ids),
    onSuccess: () => {
      setFeedback('Seiten zusammengefuehrt.')
      setSelected(new Set())
      onMutated?.()
    },
    onError: (err) =>
      setFeedback(
        `Merge fehlgeschlagen: ${err?.response?.data?.detail?.detail || err?.message || 'unbekannt'}`,
      ),
  })

  const unmergeMutation = useMutation({
    mutationFn: (pageGroupId) => importApi.unmergeCandidates(jobId, pageGroupId),
    onSuccess: () => {
      setFeedback('Gruppe aufgeloest.')
      onMutated?.()
    },
    onError: (err) =>
      setFeedback(
        `Unmerge fehlgeschlagen: ${err?.response?.data?.detail?.detail || err?.message || 'unbekannt'}`,
      ),
  })

  function toggleSelect(id) {
    setSelected((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  const selectedArr = Array.from(selected)
  const canMerge = selectedArr.length >= 2
  const mutationBusy =
    validateMutation.isPending ||
    mergeMutation.isPending ||
    unmergeMutation.isPending ||
    rejectMutation.isPending ||
    deleteMutation.isPending

  function requestDelete(candidate) {
    const raw = candidate?.raw_payload || {}
    setDeleteTarget({
      id: candidate?.id,
      contractorName: raw?.contractor_name || contractorName || '',
      fileName: raw?.original_filename || '',
    })
  }

  function confirmDelete() {
    if (!deleteTarget?.id) return
    deleteMutation.mutate(deleteTarget.id, {
      onSettled: () => setDeleteTarget(null),
    })
  }

  return (
    <section className="askb-card p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <p className="text-xs uppercase tracking-[0.24em] text-text-muted">
            Review Board
          </p>
          <p className="mt-1 text-sm text-text-primary">
            {contractorName ? `Contractor: ${contractorName}` : 'Kein Contractor aktiv'}
            {' | '}
            {candidates?.length || 0} Kandidaten
          </p>
          {!contractorId && derivedAgg ? (
            <p className="mt-2 text-[11px] text-warning">
              Keine Contractor-ID am Queue-Eintrag – Stammdaten-Uebernahme ist nicht moeglich, bis ein
              Match existiert.
            </p>
          ) : null}
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            className={`rounded border px-3 py-1.5 text-xs uppercase tracking-[0.18em] ${contractorId ? 'border-accent-soft/60 bg-accent-soft/10 text-text-primary hover:bg-accent-soft/20' : 'border-border-glow/30 text-text-faint opacity-50'}`}
            disabled={!contractorId}
            onClick={() => setEditDrawerOpen(true)}
            title="Vollstaendige Stammdaten im Drawer bearbeiten"
          >
            Stammdaten bearbeiten
          </button>
          <button
            type="button"
            className={`rounded border px-3 py-1.5 text-xs uppercase tracking-[0.18em] ${canMerge ? 'border-accent-soft/60 bg-accent-soft/10 text-text-primary hover:bg-accent-soft/20' : 'border-border-glow/30 text-text-faint opacity-50'}`}
            disabled={!canMerge || mergeMutation.isPending}
            onClick={() => mergeMutation.mutate(selectedArr)}
          >
            {selectedArr.length} ausgewaehlt - Seiten zusammenfuehren
          </button>
          <button
            type="button"
            className={`rounded border px-3 py-1.5 text-xs uppercase tracking-[0.18em] ${canCommit ? 'border-success/60 bg-success/10 text-success hover:bg-success/20' : 'border-border-glow/30 text-text-faint opacity-50'}`}
            disabled={!canCommit}
            onClick={() => onCommit?.()}
          >
            Contractor committen
          </button>
        </div>
        <ContractorEditDrawer
          contractorId={contractorId}
          open={editDrawerOpen && Boolean(contractorId)}
          onClose={() => setEditDrawerOpen(false)}
          onSaved={() => onMutated?.()}
        />
      </div>

      {derivedAgg ? (
        <div className="mt-5 rounded border border-accent-soft/30 bg-accent-soft/5 p-4">
          <p className="text-[10px] uppercase tracking-[0.22em] text-text-faint">
            Aggregierte Stammdaten-Vorschlag (hoechste Confidence)
          </p>
          <dl className="mt-3 grid gap-2 text-[11px] text-text-muted sm:grid-cols-2 lg:grid-cols-3">
            <AggLine label="Strasse" val={aggAddr.street} checked={useStreet} on={(v) => setUseStreet(v)} />
            <AggLine label="Nr." val={aggAddr.house_number} checked={useHouse} on={(v) => setUseHouse(v)} />
            <AggLine label="PLZ" val={aggAddr.postal_code} checked={usePostal} on={(v) => setUsePostal(v)} />
            <AggLine label="Ort" val={aggAddr.city} checked={useCity} on={(v) => setUseCity(v)} />
            <AggLine label="Land" val={aggAddr.country} checked={useCountry} on={(v) => setUseCountry(v)} />
            <AggLine label="Telefon" val={derivedAgg.phone} checked={usePhone} on={(v) => setUsePhone(v)} />
            <AggLine label="E-Mail" val={derivedAgg.email} checked={useEmail} on={(v) => setUseEmail(v)} />
            <AggLine label="NIP (PL)" val={derivedAgg.tax_id_pl_nip} checked={useNip} on={(v) => setUseNip(v)} />
          </dl>
          <label className="mt-4 flex cursor-pointer items-center gap-2 text-[11px] text-text-muted">
            <input
              type="checkbox"
              checked={overwriteDerived}
              onChange={(e) => setOverwriteDerived(e.target.checked)}
              className="accent-accent-soft"
            />
            Vorhandene Contractor-Felder ueberschreiben (ansonsten nur Leere fuellen)
          </label>
          <button
            type="button"
            className={`mt-4 rounded border px-4 py-2 text-[11px] uppercase tracking-[0.18em] ${contractorId && !applyDerivedMutation.isPending ? 'border-success/50 bg-success/10 text-success hover:bg-success/20' : 'border-border-glow/30 text-text-faint opacity-50'}`}
            disabled={!contractorId || applyDerivedMutation.isPending}
            onClick={() => contractorId && applyDerivedMutation.mutate(buildApplyDerivedBody())}
          >
            Ausgewaehlte Felder auf Contractor uebernehmen
          </button>
        </div>
      ) : null}

      {feedback && (
        <p className="mt-3 rounded border border-border-glow/50 bg-bg-base/40 px-3 py-2 text-xs text-text-muted">
          {feedback}
        </p>
      )}

      <div className="mt-4 space-y-6">
        {groups.map((group) => (
          <div
            key={group.page_group_id}
            className="rounded border border-accent-soft/40 bg-accent-soft/5 p-3"
          >
            <div className="mb-2 flex items-center justify-between">
              <p className="text-[10px] uppercase tracking-[0.22em] text-text-faint">
                Seitengruppe (page_group_id: {group.page_group_id.slice(0, 8)}...)
              </p>
              <button
                type="button"
                className="rounded border border-border-glow px-2 py-1 text-[10px] uppercase tracking-[0.18em] text-text-muted hover:bg-bg-base/40"
                onClick={() => unmergeMutation.mutate(group.page_group_id)}
                disabled={unmergeMutation.isPending}
              >
                Gruppe aufloesen
              </button>
            </div>
            <div className="grid gap-3 lg:grid-cols-2">
              {group.items.map((c) => (
                <CandidateCard
                  key={c.id}
                  candidate={c}
                  selected={selected.has(c.id)}
                  onToggleSelect={() => toggleSelect(c.id)}
                  onValidate={(payload) =>
                    validateMutation.mutate({ id: c.id, payload })
                  }
                  onReject={() => rejectMutation.mutate(c.id)}
                  onDelete={() => requestDelete(c)}
                  busy={mutationBusy}
                  docTypes={scheineDocTypes}
                  docTypesLoading={docTypesQuery.isLoading}
                  docTypeLabelByCode={docTypeLabelByCode}
                  showPageBadge
                />
              ))}
            </div>
          </div>
        ))}

        <div className="grid gap-3 lg:grid-cols-2">
          {solos.map((c) => (
            <CandidateCard
              key={c.id}
              candidate={c}
              selected={selected.has(c.id)}
              onToggleSelect={() => toggleSelect(c.id)}
              onValidate={(payload) => validateMutation.mutate({ id: c.id, payload })}
              onReject={() => rejectMutation.mutate(c.id)}
              onDelete={() => requestDelete(c)}
              busy={mutationBusy}
              docTypes={scheineDocTypes}
              docTypesLoading={docTypesQuery.isLoading}
              docTypeLabelByCode={docTypeLabelByCode}
            />
          ))}
        </div>

        {!groups.length && !solos.length && (
          <p className="text-sm text-text-muted">
            Keine Kandidaten fuer diesen Contractor (zuerst extrahieren).
          </p>
        )}
      </div>
      {deleteTarget && (
        <div className="fixed inset-0 z-40 flex items-center justify-center bg-black/60 p-4">
          <div className="w-full max-w-lg rounded border border-danger/40 bg-bg-elev p-5 shadow-2xl">
            <p className="text-xs uppercase tracking-[0.24em] text-danger">
              Kandidat loeschen
            </p>
            <p className="mt-2 text-sm text-text-primary">
              Diese Kandidaten-Zeile wird nur aus dem Staging geloescht.
            </p>
            <p className="mt-1 text-xs text-text-muted">
              SharePoint-Dateien bleiben unveraendert.
            </p>
            <p className="mt-3 text-xs text-text-muted">
              Contractor: {deleteTarget.contractorName || '—'}
              <br />
              Datei: {deleteTarget.fileName || '—'}
            </p>
            <div className="mt-4 flex flex-wrap gap-2">
              <button
                type="button"
                className="rounded border border-danger/60 bg-danger/10 px-3 py-1.5 text-xs uppercase tracking-[0.18em] text-danger hover:bg-danger/20"
                onClick={confirmDelete}
                disabled={deleteMutation.isPending}
              >
                {deleteMutation.isPending ? 'Loescht …' : 'Ja, loeschen'}
              </button>
              <button
                type="button"
                className="rounded border border-border-glow/60 px-3 py-1.5 text-xs uppercase tracking-[0.18em] text-text-muted hover:border-accent-soft/60 hover:text-text-primary"
                onClick={() => setDeleteTarget(null)}
                disabled={deleteMutation.isPending}
              >
                Abbrechen
              </button>
            </div>
          </div>
        </div>
      )}
    </section>
  )
}

function AggLine({ label, val, checked, on }) {
  const hasVal = Boolean(val && String(val).trim())
  return (
    <div className="flex items-start gap-2 rounded border border-border-glow/40 bg-bg-base/30 px-2 py-2">
      <input
        type="checkbox"
        checked={checked && hasVal}
        disabled={!hasVal}
        onChange={(e) => on(e.target.checked)}
        className="accent-accent-soft mt-0.5"
      />
      <div>
        <p className="text-[9px] uppercase tracking-[0.18em] text-text-faint">{label}</p>
        <p className="text-[12px] text-text-primary">{hasVal ? val : '—'}</p>
      </div>
    </div>
  )
}

function CandidateCard({
  candidate,
  selected,
  onToggleSelect,
  onValidate,
  onReject,
  onDelete,
  busy,
  showPageBadge,
  docTypes = [],
  docTypesLoading = false,
  docTypeLabelByCode,
}) {
  const extracted = candidate.extracted || {}
  const derived = extracted.derived_contact || {}
  const derAddr = derived.address || {}
  const raw = candidate.raw_payload || {}
  const [tab, setTab] = useState('felder')
  const [typeCode, setTypeCode] = useState(extracted.document_type_code || '')
  const [issueDate, setIssueDate] = useState(extracted.issue_date || '')
  const [expiry, setExpiry] = useState(extracted.expiry_date || '')
  const [schein, setSchein] = useState(extracted.schein_number || extracted.document_number || '')
  const [scheinFormValues, setScheinFormValues] = useState({
    document_number: extracted.schein_number || extracted.document_number || '',
    entity_id: derived.entity_id || extracted.entity_id || '',
    contact_id: derived.contact_id || extracted.contact_id || '',
  })

  useEffect(() => {
    setTypeCode(extracted.document_type_code || '')
    setIssueDate(extracted.issue_date || '')
    setExpiry(extracted.expiry_date || extracted.valid_until || '')
    const docNum = extracted.schein_number || extracted.document_number || ''
    setSchein(docNum)
    setScheinFormValues({
      document_number: docNum,
      entity_id: derived.entity_id || extracted.entity_id || '',
      contact_id: derived.contact_id || extracted.contact_id || '',
    })
  }, [
    candidate.id,
    extracted.document_type_code,
    extracted.issue_date,
    extracted.expiry_date,
    extracted.schein_number,
  ])

  const isValidated = candidate.review_status === 'validated'
  const previewUrl = importApi.candidatePreviewUrl(candidate.id)
  const currentTypeLabel = docTypeLabelByCode?.get?.(typeCode) || typeCode
  const typeOptions = useMemo(() => {
    const opts = docTypes.slice()
    if (typeCode && !opts.some((row) => row.code === typeCode)) {
      opts.unshift({
        code: typeCode,
        label_de: currentTypeLabel || typeCode,
      })
    }
    return opts
  }, [docTypes, typeCode, currentTypeLabel])

  return (
    <div
      className={`rounded border p-3 ${selected ? 'border-accent-soft bg-accent-soft/10' : 'border-border-glow bg-bg-base/40'}`}
    >
      <div className="flex items-start justify-between gap-2">
        <div className="flex items-center gap-2">
          <input
            type="checkbox"
            checked={selected}
            onChange={onToggleSelect}
            className="accent-accent-soft"
          />
          <p className="text-xs font-medium text-text-primary break-all">
            {raw.original_filename || 'unbekannt.pdf'}
          </p>
        </div>
        <div className="flex items-center gap-2">
          {showPageBadge && raw.page_index != null && (
            <span className="rounded border border-accent-soft/50 bg-accent-soft/10 px-2 py-0.5 text-[10px] uppercase tracking-[0.18em] text-text-primary">
              Seite {raw.page_index + 1}
            </span>
          )}
          <span
            className={`rounded border px-2 py-0.5 text-[10px] uppercase tracking-[0.18em] ${isValidated ? 'border-success/40 bg-success/10 text-success' : 'border-warning/40 bg-warning/10 text-warning'}`}
          >
            {candidate.review_status}
          </span>
        </div>
      </div>

      <div className="mt-2 flex flex-wrap gap-1">
        {['felder', 'kontakt', 'pl', 'de', 'pdf'].map((t) => (
          <button
            key={t}
            type="button"
            className={`rounded px-2 py-1 text-[10px] uppercase tracking-[0.18em] ${tab === t ? 'bg-accent-soft/20 text-text-primary' : 'bg-bg-elev/60 text-text-muted'}`}
            onClick={() => setTab(t)}
          >
            {t === 'felder'
              ? 'Felder'
              : t === 'kontakt'
                ? 'Kontakt-OCR'
                : t === 'pl'
                  ? 'Polnisch (OCR)'
                  : t === 'de'
                    ? 'Deutsch (Uebersetzt)'
                    : 'PDF Preview'}
          </button>
        ))}
      </div>

      {tab === 'felder' && (
        <div className="mt-3 grid gap-3 text-xs">
          <iframe
            title={`PDF Vorschau ${candidate.id}`}
            src={previewUrl}
            className="h-48 w-full rounded border border-border-glow/40 bg-bg-base/40"
          />
          <Field label="Schein-Typ">
            <select
              className="askb-input py-1.5 text-xs"
              value={typeCode}
              disabled={docTypesLoading && typeOptions.length === 0}
              onChange={(e) => setTypeCode(e.target.value)}
            >
              {!typeCode && (
                <option value="">— Dokumenttyp waehlen —</option>
              )}
              {docTypesLoading && typeOptions.length === 0 && (
                <option value="">Lade Dokumenttypen …</option>
              )}
              {typeOptions.map((opt) => (
                <option key={opt.code} value={opt.code}>
                  {opt.label_de || opt.code}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Ausstellungsdatum">
            <input
              className="askb-input py-1.5 text-xs"
              type="date"
              value={issueDate || ''}
              onChange={(e) => setIssueDate(e.target.value)}
            />
          </Field>
          <Field label="Ablaufdatum">
            <input
              className="askb-input py-1.5 text-xs"
              type="date"
              value={expiry || ''}
              onChange={(e) => setExpiry(e.target.value)}
            />
          </Field>
          <Field label="Scheinnummer (document_number)">
            <DocumentFormRenderer
              module={subscheinFormModule}
              values={scheinFormValues}
              visibleKeys={['document_number', 'entity_id', 'contact_id']}
              fieldMeta={{
                entity_id: { validation_state: scheinFormValues.entity_id ? 'filled' : 'empty' },
                contact_id: { validation_state: scheinFormValues.contact_id ? 'filled' : 'empty' },
              }}
              onChange={(key, value) => {
                setScheinFormValues((prev) => ({ ...prev, [key]: value }))
                if (key === 'document_number') setSchein(String(value || ''))
              }}
            />
            <div className="mt-2 flex gap-4 text-xs">
              <span className="flex items-center gap-1">
                Entität <MatchTrafficLight status={scheinFormValues.entity_id ? 'match' : 'no_match'} />
              </span>
              <span className="flex items-center gap-1">
                Kontakt <MatchTrafficLight status={scheinFormValues.contact_id ? 'match' : 'no_match'} />
              </span>
            </div>
          </Field>
          <div className="flex flex-wrap gap-2">
            <span className="text-[10px] uppercase tracking-[0.18em] text-text-faint">
              Confidence: {extracted.confidence ?? '—'}
            </span>
            {(extracted.flags || []).map((f) => (
              <span
                key={f}
                className="rounded border border-warning/40 bg-warning/10 px-2 py-0.5 text-[10px] uppercase tracking-[0.16em] text-warning"
              >
                {f}
              </span>
            ))}
          </div>
          <div className="mt-2 flex flex-wrap gap-2">
            <button
              type="button"
              className="rounded border border-success/40 bg-success/10 px-3 py-1.5 text-xs uppercase tracking-[0.18em] text-success hover:bg-success/20"
              onClick={() =>
                onValidate({
                  document_type_code: typeCode,
                  issue_date: issueDate || null,
                  expiry_date: expiry || null,
                  document_number: scheinFormValues.document_number || schein || null,
                  schein_number: scheinFormValues.document_number || schein || null,
                  entity_id: scheinFormValues.entity_id || null,
                  contact_id: scheinFormValues.contact_id || null,
                  review_status: 'validated',
                })
              }
            >
              Validieren
            </button>
            <button
              type="button"
              className="rounded border border-border-glow px-3 py-1.5 text-xs uppercase tracking-[0.18em] text-text-muted hover:bg-bg-base/40"
              onClick={() =>
                onValidate({
                  document_type_code: typeCode,
                  issue_date: issueDate || null,
                  expiry_date: expiry || null,
                  document_number: scheinFormValues.document_number || schein || null,
                  schein_number: scheinFormValues.document_number || schein || null,
                  entity_id: scheinFormValues.entity_id || null,
                  contact_id: scheinFormValues.contact_id || null,
                  review_status: 'classified',
                })
              }
            >
              Zuruecksetzen
            </button>
            <button
              type="button"
              className="rounded border border-warning/50 bg-warning/10 px-3 py-1.5 text-xs uppercase tracking-[0.18em] text-warning hover:bg-warning/20"
              disabled={busy}
              onClick={() => onReject?.()}
            >
              Ablehnen (rejected)
            </button>
            <button
              type="button"
              className="rounded border border-danger/50 bg-danger/10 px-3 py-1.5 text-xs uppercase tracking-[0.18em] text-danger hover:bg-danger/20"
              disabled={busy}
              onClick={() => onDelete?.()}
            >
              Loeschen
            </button>
          </div>
        </div>
      )}

      {tab === 'kontakt' && (
        <div className="mt-3 space-y-1 rounded border border-border-glow/50 bg-bg-base/40 p-2 text-[11px] text-text-muted">
          <RowKV k="Flags" v={(extracted.derived_contact_flags || []).join(', ') || '—'} />
          <RowKV k="Strasse" v={derAddr.street} />
          <RowKV k="Nr." v={derAddr.house_number} />
          <RowKV k="PLZ" v={derAddr.postal_code} />
          <RowKV k="Ort" v={derAddr.city} />
          <RowKV k="Land" v={derAddr.country} />
          <RowKV k="Telefon" v={derived.phone} />
          <RowKV k="E-Mail" v={derived.email} />
          <RowKV k="NIP" v={derived.tax_id_pl_nip} />
        </div>
      )}

      {tab === 'pl' && (
        <pre className="mt-3 max-h-72 overflow-auto whitespace-pre-wrap rounded border border-border-glow/40 bg-bg-base/40 p-2 text-[11px] text-text-muted">
          {raw.ocr_text || '(kein OCR-Text)'}
        </pre>
      )}

      {tab === 'de' && (
        <pre className="mt-3 max-h-72 overflow-auto whitespace-pre-wrap rounded border border-success/30 bg-success/5 p-2 text-[11px] text-text-primary">
          {raw.translation_text_de || '(keine deutsche Uebersetzung verfuegbar)'}
        </pre>
      )}

      {tab === 'pdf' && (
        <div className="mt-3 space-y-2">
          <iframe
            title={`PDF Vorschau ${candidate.id} full`}
            src={previewUrl}
            className="h-96 w-full rounded border border-border-glow/40 bg-bg-base/40"
          />
          <div className="flex flex-wrap gap-3 text-[11px] text-text-muted">
            {raw.web_url && (
              <a
                href={raw.web_url}
                target="_blank"
                rel="noreferrer"
                className="text-accent-soft underline"
              >
                In SharePoint oeffnen
              </a>
            )}
            <a
              href={previewUrl}
              target="_blank"
              rel="noreferrer"
              className="text-accent-soft underline"
            >
              PDF in neuem Tab
            </a>
          </div>
        </div>
      )}
    </div>
  )
}

function RowKV({ k, v }) {
  return (
    <div className="flex gap-2">
      <span className="w-28 text-text-faint">{k}</span>
      <span className="text-text-primary">{v && String(v).trim() ? String(v) : '—'}</span>
    </div>
  )
}

function Field({ label, children }) {
  return (
    <label className="flex items-center gap-2">
      <span className="w-32 text-[10px] uppercase tracking-[0.18em] text-text-faint">
        {label}
      </span>
      <span className="flex-1">{children}</span>
    </label>
  )
}
