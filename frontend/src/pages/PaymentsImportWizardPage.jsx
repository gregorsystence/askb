import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useBatchStatus } from '../app/BatchStatusContext'
import { PaymentsBatchStatusPanel } from '../components/batch/PaymentsBatchStatusPanel'
import { PaymentBankReviewModal } from '../components/payments/PaymentBankReviewModal'
import { PaymentStageBankCell } from '../components/payments/PaymentStageBankCell'
import { PaymentDataTakeoverPanel } from '../components/payments/PaymentDataTakeoverPanel'
import {
  PaymentStageMatchingColumn,
  paymentMatchPercents,
  resolvePaymentContactId,
  resolvePaymentFieldStatus,
} from '../components/payments/PaymentStageMatchingColumn'
import { formatCommitBlockers, formatReviewHints } from '../components/payments/PaymentMatchBars'
import { CreateEntityWhileClassifyingModal } from '../components/classification/CreateEntityWhileClassifyingModal'
import { PaymentClassificationWorkspace } from './payment_import/PaymentClassificationWorkspace'
import { PaymentStageItemDetailPanel } from './payment_import/PaymentStageItemDetailPanel'
import { paymentPrefillSuggestion, paymentRowAsStageRow } from './payment_import/paymentRowAsStageRow'
import {
  buildCreateEntitySubmitPayload,
  defaultCreateEntityValues,
} from './payment_import/createEntityForClassification'
import {
  contractorsApi,
  contractorContactsApi,
  contactsApi,
  customerContactsApi,
  customersApi,
  finanzenApi,
  formsApi,
  mandantsApi,
  mandantContactsApi,
  supplierContactsApi,
  suppliersApi,
} from '../lib/api'
import { formatEuroDE } from '../lib/currencyFormat'
import { buildPostingAccountOptions } from '../lib/postingAccountLabels'
import {
  paymentPartyDirectionLabel,
  resolveCounterpartyAccountHolder,
  resolvePaymentParties,
} from '../lib/paymentPartyDisplay'

const STAGE_LIST_LIMIT = 150
const BATCH_RUN_TOP = 150

const MATCHING_SELECT_CLASS =
  'w-full min-w-[240px] rounded border border-border-glow/70 bg-bg-base/70 px-2 py-1.5 text-[11px] text-text-primary outline-none'

const MATCHING_STATUS_OPTIONS = [
  { value: 'unmatched', label: 'Offen' },
  { value: 'needs_review', label: 'Prüfen' },
  { value: 'matched', label: 'Gematcht' },
]

function clipText(text, max = 96) {
  const t = String(text || '').trim()
  if (!t) return '—'
  return t.length <= max ? t : `${t.slice(0, max)}…`
}

function directionLabel(direction) {
  return paymentPartyDirectionLabel(direction)
}

function matchingStatusLabel(status) {
  return MATCHING_STATUS_OPTIONS.find((opt) => opt.value === status)?.label || status || '—'
}

function readableError(err) {
  const status = err?.response?.status
  const detail = err?.response?.data?.detail
  if (status === 502) {
    return typeof detail === 'string' && detail
      ? `Backend/BB nicht erreichbar: ${detail}`
      : 'Backend nicht erreichbar (502) — bitte Seite neu laden. War das Backend gerade neu gestartet?'
  }
  if (detail === 'queue_empty') return 'Keine Zahlungen in der Queue — zuerst BB synchronisieren (ggf. Vollimport).'
  if (detail === 'bank_owner_mismatch') return 'Bankkonto gehört nicht zur gewählten Entität.'
  if (typeof detail === 'string' && detail.startsWith('commit_failed:')) {
    return detail.slice('commit_failed:'.length).trim() || detail
  }
  if (typeof detail === 'string') return detail
  if (err?.code === 'ECONNABORTED') return 'Zeitüberschreitung — BB-Sync dauert länger, bitte erneut versuchen.'
  return err?.message || 'unbekannt'
}

function clipIban(iban) {
  const t = String(iban || '').replace(/\s+/g, '')
  if (t.length <= 12) return t || '—'
  return `${t.slice(0, 4)}…${t.slice(-4)}`
}

function formatOtherContactLabel(row) {
  return [row?.contact_label, row?.firma, row?.email].filter(Boolean).join(' · ') || row?.id || '—'
}

function entityOptionsForKind(kind, { contractors, suppliers, customers, mandants, otherContacts, finanzamtOffices }) {
  if (kind === 'subunternehmer') {
    return (contractors || []).map((r) => ({
      value: r.id,
      label: [r.contractor_company, r.contractor_first_name, r.contractor_name].filter(Boolean).join(' · ') || r.id,
    }))
  }
  if (kind === 'lieferant') {
    return (suppliers || []).map((r) => ({
      value: r.id,
      label: [r.company, r.name, r.first_name].filter(Boolean).join(' · ') || r.id,
    }))
  }
  if (kind === 'kunde') {
    return (customers || []).map((r) => ({ value: r.id, label: r.company_name || r.id }))
  }
  if (kind === 'mandant') {
    return (mandants || []).map((r) => ({ value: r.id, label: r.company_name || r.id }))
  }
  if (kind === 'other_contact') {
    return (otherContacts || []).map((r) => ({ value: r.id, label: formatOtherContactLabel(r) }))
  }
  if (kind === 'finanzamt') {
    return (finanzamtOffices || []).map((r) => ({
      value: r.id,
      label: [r.name, r.city].filter(Boolean).join(' · ') || r.id,
    }))
  }
  return []
}

const PAYMENT_USER_EDIT_FIELDS = [
  'entity_kind',
  'entity_id',
  'entity_label',
  'prematch_contact_id',
  'prematch_contact_label',
  'account_holder_name',
  'bank_account_id',
  'invoice_id',
  'bb_posting_account',
]


function formatContactLabel(contact, parent = '') {
  const first = String(contact?.first_name || '').trim()
  const last = String(contact?.last_name || contact?.name || '').trim()
  const person = [first, last].filter(Boolean).join(' ')
  const parentLabel = String(parent || '').trim()
  return parentLabel && person ? `${person} (${parentLabel})` : person || parentLabel || contact?.email || contact?.id || '—'
}

function mergePaymentRowWithEdits(row, edits) {
  if (!edits?.fields) return row
  const merged = { ...row, ...edits.fields }
  const previewPatch = {}
  if (Object.prototype.hasOwnProperty.call(edits.fields, 'prematch_contact_id')) {
    previewPatch.prematch_contact_id = edits.fields.prematch_contact_id
  }
  if (Object.prototype.hasOwnProperty.call(edits.fields, 'prematch_contact_label')) {
    previewPatch.prematch_contact_label = edits.fields.prematch_contact_label
  }
  if (Object.keys(previewPatch).length > 0) {
    merged.payment_matching_preview = { ...(row.payment_matching_preview || {}), ...previewPatch }
  }
  return merged
}

function sourceLabel(source) {
  const map = { counterparty_iban: 'IBAN', buzzword_db: 'Buzzword', invoice_reference: 'Rechnung', manual: 'Manuell' }
  return map[source] || source || '—'
}

function qualityBadgeClass(quality) {
  if (quality === 'green') return 'rounded px-1.5 py-0.5 text-[10px] bg-success/20 text-success'
  if (quality === 'yellow') return 'rounded px-1.5 py-0.5 text-[10px] bg-warning/20 text-warning'
  if (quality === 'red') return 'rounded px-1.5 py-0.5 text-[10px] bg-danger/20 text-danger'
  return 'rounded px-1.5 py-0.5 text-[10px] bg-bg-base/40 text-text-muted'
}

function formatHouseAccountHint(row) {
  const display = row?.own_bank_display
  if (display?.bankname) {
    const holder = String(display.account_holder_name || '').trim()
    return holder ? `${display.bankname} — ${holder}` : display.bankname
  }
  if (row?.own_iban) {
    const bank = row?.bank_account_display?.bankname
    return bank ? `Hauskonto · ${bank} · ${clipIban(row.own_iban)}` : `Eigenes Konto · ${clipIban(row.own_iban)}`
  }
  const holder = row?.own_account_holder || row?.csv_reference?.own_account_label
  if (holder) return `Hauskonto · ${holder}`
  return null
}

function formatPrivateCounterpartyHint(row) {
  if (row?.bank_account_display?.is_inhaber_private) {
    return 'Privatkonto (Inhaber)'
  }
  return null
}

function formatOpenForCommit(row) {
  if (row.commit_eligible) {
    const hints = formatReviewHints(row.blocking_reasons)
    return hints !== '—' ? `Commit bereit · ${hints}` : 'Commit bereit'
  }
  const blockers = formatCommitBlockers(row.blocking_reasons)
  return blockers !== '—' ? blockers : 'Unvollständig'
}

function isPaymentCommitItemMissingError(message) {
  const text = String(message || '').trim().toLowerCase()
  return text === 'stage item not found' || text === 'stage_item_not_found'
}

function paymentCommitItemMissingMessage() {
  return 'Zahlung nicht mehr in Stage (bereits committet, Run gewechselt oder veraltet — Zeile wird ausgeblendet)'
}

function resolveCommitRunId(row, sessionRunId) {
  return String(row?.run_id || sessionRunId || '').trim() || null
}

function contactChoicesForRow(row, contactLists, entityLists, useFullLists = false) {
  const entityKind = resolveRowEntityKind(row)
  const entityId = resolveRowEntityId(row)
  const preview = row?.payment_matching_preview || {}
  const entscheidung = row?.matching_reasons?.entscheidung || {}
  const selectedId = resolvePaymentContactId(row, [])
  const selectedLabel = String(
    preview.prematch_contact_label || entscheidung.prematch_contact_label || row?.prematch_contact_label || '',
  ).trim()

  const seed = selectedId
    ? [{ value: selectedId, label: selectedLabel || resolveRowEntityLabel(row) || selectedId }]
    : []

  if (!useFullLists) {
    return seed
  }

  const { contractorContacts, customerContacts, supplierContacts, mandantContacts } = contactLists
  const { contractors, customers, suppliers, mandants } = entityLists
  const contractorById = new Map((contractors || []).map((r) => [String(r.id), r]))
  const customerById = new Map((customers || []).map((r) => [String(r.id), r]))
  const supplierById = new Map((suppliers || []).map((r) => [String(r.id), r]))
  const mandantById = new Map((mandants || []).map((r) => [String(r.id), r]))

  let choices = []
  if (entityKind === 'subunternehmer') {
    choices = (contractorContacts || [])
      .filter((cc) => !entityId || String(cc.contractor_id) === entityId)
      .map((cc) => ({
        value: cc.id,
        label: formatContactLabel(cc, contractorById.get(String(cc.contractor_id))?.contractor_company || contractorById.get(String(cc.contractor_id))?.contractor_name),
      }))
    if (entityId && !choices.some((c) => String(c.value) === entityId)) {
      choices = [{ value: entityId, label: `${row?.entity_label || entityId} (Entität)` }, ...choices]
    }
  } else if (entityKind === 'kunde') {
    choices = (customerContacts || [])
      .filter((cc) => !entityId || String(cc.customer_id) === entityId)
      .map((cc) => ({
        value: cc.id,
        label: formatContactLabel(cc, customerById.get(String(cc.customer_id))?.company_name),
      }))
  } else if (entityKind === 'lieferant') {
    choices = (supplierContacts || [])
      .filter((sc) => !entityId || String(sc.supplier_id) === entityId)
      .map((sc) => ({
        value: sc.id,
        label: formatContactLabel(sc, supplierById.get(String(sc.supplier_id))?.company || supplierById.get(String(sc.supplier_id))?.name),
      }))
  } else if (entityKind === 'mandant') {
    choices = (mandantContacts || [])
      .filter((mc) => !entityId || String(mc.mandant_id) === entityId)
      .map((mc) => ({
        value: mc.id,
        label: formatContactLabel(mc, mandantById.get(String(mc.mandant_id))?.company_name),
      }))
  } else if (entityKind === 'other_contact') {
    choices = (entityLists.otherContacts || [])
      .filter((oc) => !entityId || String(oc.id) === entityId)
      .map((oc) => ({
        value: oc.id,
        label: formatOtherContactLabel(oc),
      }))
  }

  if (selectedId && !choices.some((c) => String(c.value) === selectedId)) {
    choices = [{ value: selectedId, label: selectedLabel || selectedId }, ...choices]
  }
  return choices
}

function topEntityCandidate(row) {
  const cands = Array.isArray(row?.match_candidates) ? row.match_candidates : []
  return cands.find((c) => c?.kind && c?.id) || null
}

function resolveRowEntityKind(row) {
  return String(row?.entity_kind || topEntityCandidate(row)?.kind || '').trim()
}

function resolveRowEntityId(row) {
  return String(row?.entity_id || topEntityCandidate(row)?.id || '').trim()
}

function resolveRowEntityLabel(row) {
  return String(
    row?.entity_label
    || row?.matching_reasons?.entscheidung?.entity_label
    || topEntityCandidate(row)?.label
    || '',
  ).trim()
}

function entityChoicesForRow(row, entityLists, useFullLists = false) {
  const kind = resolveRowEntityKind(row)
  const selectedId = resolveRowEntityId(row)
  const selectedLabel = resolveRowEntityLabel(row)
  const seed = selectedId
    ? [{ value: selectedId, label: selectedLabel || selectedId }]
    : []
  if (!useFullLists) {
    return seed
  }
  const choices = entityOptionsForKind(kind, entityLists)
  if (selectedId && !choices.some((c) => String(c.value) === selectedId)) {
    return [...seed, ...choices]
  }
  return choices.length ? choices : seed
}

function bankOptionsForRow(row, bundle) {
  const options = []
  const seen = new Set()
  const push = (value, label) => {
    const key = String(value || '')
    if (!key || seen.has(key)) return
    seen.add(key)
    options.push({ value: key, label })
  }
  const linkedFromBundle = (bundle?.abgleich?.bank_candidates || []).find(
    (c) => c.bank_account_id && String(c.bank_account_id) === String(row.bank_account_id),
  )
  if (row.bank_account_id) {
    const linkedLabel = linkedFromBundle?.label
      || row.suggested_bank_account?.label
      || (row.counterparty_iban ? `IBAN ${clipIban(row.counterparty_iban)}` : null)
      || 'Verknüpftes Konto'
    push(row.bank_account_id, linkedLabel)
  }
  const suggested = row.suggested_bank_account
  if (suggested?.id && String(suggested.id) !== String(row.bank_account_id)) {
    push(
      suggested.id,
      `Vorgeschlagen: ${suggested.label || suggested.iban || suggested.account_holder_name || 'Bank'}`,
    )
  }
  for (const cand of bundle?.abgleich?.bank_candidates || []) {
    if (cand.bank_account_id) push(cand.bank_account_id, cand.label || cand.reference || 'Bank')
  }
  return options
}

function invoiceOptionsForRow(row, bundle) {
  const options = []
  const seen = new Set()
  const push = (value, label) => {
    const key = String(value || '')
    if (!key || seen.has(key)) return
    seen.add(key)
    options.push({ value: key, label })
  }
  const linkedFromBundle = (bundle?.abgleich?.invoice_candidates || []).find(
    (c) => c.invoice_id && String(c.invoice_id) === String(row.invoice_id),
  )
  if (row.invoice_id) {
    push(row.invoice_id, row.invoice_nr_extracted || linkedFromBundle?.invoice_nr || linkedFromBundle?.label || 'Rechnung')
  }
  for (const cand of bundle?.abgleich?.invoice_candidates || []) {
    if (cand.invoice_id) push(cand.invoice_id, cand.invoice_nr || cand.label || 'Rechnung')
  }
  for (const cand of row.match_candidates || []) {
    if (cand.invoice_id) push(cand.invoice_id, cand.invoice_nr || cand.label || 'Rechnung')
  }
  return options
}

function shouldPollPaymentsRun(status) {
  return status == null || status === 'running' || status === 'paused'
}

function syncInterpretationMessage(data, pending = 0) {
  if (!data) return null
  if (data.error) return `BB-Sync fehlgeschlagen: ${data.error}`
  const seen = data.seen ?? 0
  const inserted = data.inserted ?? 0
  const already = data.already_in_db ?? data.skipped ?? 0
  const interp = data.interpretation
  if (interp === 'all_known') {
    return `${seen} BB-Buchungen im Fenster — alle ${already} bereits in der Queue. ${pending} pending → Run starten.`
  }
  if (interp === 'empty_window') {
    return `Keine neuen BB-Zeilen im Delta-Fenster. ${pending} Buchungen warten in der Queue.`
  }
  if (interp === 'new_rows') {
    return `${inserted} neue Buchungen importiert (${seen} im Fenster gesehen).`
  }
  return `${seen} gesehen · ${inserted} neu · ${already} bereits bekannt`
}

export function PaymentsImportWizardPage() {
  const { open: batchStatusOpen, setOpen: setBatchStatusOpen, setSummary: setBatchStatusSummary, setPanel: setBatchPanel } = useBatchStatus()
  const [runId, setRunId] = useState(null)
  const [expandedId, setExpandedId] = useState(null)
  const [createEntityForm, setCreateEntityForm] = useState(null)
  const [bundleByItemId, setBundleByItemId] = useState({})
  const [bundleLoadingId, setBundleLoadingId] = useState(null)
  const [bankReviewId, setBankReviewId] = useState(null)
  const [selectedIds, setSelectedIds] = useState([])
  const [userEditsById, setUserEditsById] = useState({})
  const [candidateByItemId, setCandidateByItemId] = useState({})
  const [mandantId, setMandantId] = useState('')
  const [dateFrom, setDateFrom] = useState('')
  const [dateTo, setDateTo] = useState('')
  const [direction, setDirection] = useState('all')
  const [matchingFilter, setMatchingFilter] = useState('all')
  const [fullBackfill, setFullBackfill] = useState(false)
  const [notice, setNotice] = useState('')
  const [syncResult, setSyncResult] = useState(null)
  const [offerRunAfterRequeue, setOfferRunAfterRequeue] = useState(false)
  const [commitProgress, setCommitProgress] = useState(null)
  const [dismissedStageIds, setDismissedStageIds] = useState([])
  const [entityListsRequested, setEntityListsRequested] = useState(false)
  const commitInFlightRef = useRef(false)
  const prevRunStatusRef = useRef(null)

  const requestEntityLists = useCallback(() => {
    setEntityListsRequested(true)
  }, [])

  useEffect(() => {
    // Volles Panel nur im Page-Aside (wie E-Mail) — AppShell-Zahnrad zeigt nur Summary, kein zweites Panel.
    setBatchPanel(null)
    return () => setBatchPanel(null)
  }, [setBatchPanel])

  const filterParams = useMemo(() => {
    const p = {}
    if (mandantId) p.mandant_id = mandantId
    if (dateFrom) p.date_from = dateFrom
    if (dateTo) p.date_to = dateTo
    if (direction !== 'all') p.direction = direction
    return p
  }, [mandantId, dateFrom, dateTo, direction])

  const mandantsQuery = useQuery({
    queryKey: ['mandants-for-payments-prematch'],
    queryFn: () => mandantsApi.list(),
    enabled: entityListsRequested,
    staleTime: 300_000,
  })
  const contractorsQuery = useQuery({
    queryKey: ['contractors-for-payments-prematch'],
    queryFn: () => contractorsApi.list(),
    enabled: entityListsRequested,
    staleTime: 300_000,
  })
  const suppliersQuery = useQuery({
    queryKey: ['suppliers-for-payments-prematch'],
    queryFn: () => suppliersApi.list(),
    enabled: entityListsRequested,
    staleTime: 300_000,
  })
  const customersQuery = useQuery({
    queryKey: ['customers-for-payments-prematch'],
    queryFn: () => customersApi.list(),
    enabled: entityListsRequested,
    staleTime: 300_000,
  })
  const contractorContactsQuery = useQuery({
    queryKey: ['contractor-contacts-for-payments-prematch'],
    queryFn: () => contractorContactsApi.list(),
    enabled: entityListsRequested,
    staleTime: 300_000,
  })
  const customerContactsQuery = useQuery({
    queryKey: ['customer-contacts-for-payments-prematch'],
    queryFn: () => customerContactsApi.list(),
    enabled: entityListsRequested,
    staleTime: 300_000,
  })
  const supplierContactsQuery = useQuery({
    queryKey: ['supplier-contacts-for-payments-prematch'],
    queryFn: () => supplierContactsApi.list(),
    enabled: entityListsRequested,
    staleTime: 300_000,
  })
  const mandantContactsQuery = useQuery({
    queryKey: ['mandant-contacts-for-payments-prematch'],
    queryFn: () => mandantContactsApi.list(),
    enabled: entityListsRequested,
    staleTime: 300_000,
  })
  const otherContactsQuery = useQuery({
    queryKey: ['other-contacts-for-payments-prematch'],
    queryFn: () => contactsApi.listOther(),
    enabled: entityListsRequested,
    staleTime: 300_000,
  })
  const finanzamtOfficesQuery = useQuery({
    queryKey: ['finanzamt-offices-for-payments-prematch'],
    queryFn: () => finanzenApi.finanzamt.listOffices({}),
    enabled: entityListsRequested,
    staleTime: 300_000,
  })
  const postingAccountsQuery = useQuery({
    queryKey: ['payment-posting-accounts'],
    queryFn: () => finanzenApi.payments.listPostingAccounts(),
    staleTime: 600_000,
  })

  const bbStatusQuery = useQuery({
    queryKey: ['payments-bb-status'],
    queryFn: () => finanzenApi.payments.bbStatus(),
    refetchInterval: 60_000,
    staleTime: 30_000,
  })

  const queueStatsQuery = useQuery({
    queryKey: ['payments-queue-stats', filterParams],
    queryFn: () => finanzenApi.payments.queueStats(filterParams),
    refetchInterval: 5000,
  })

  const queueErrorsQuery = useQuery({
    queryKey: ['payments-queue-errors'],
    queryFn: () => finanzenApi.payments.queueErrors({ limit: 20 }),
    refetchInterval: 10000,
  })

  const requeueMutation = useMutation({
    mutationFn: () => finanzenApi.payments.requeueStaged(500),
    onSuccess: (data) => {
      setOfferRunAfterRequeue(true)
      setNotice(`${data.requeued} staged Zahlungen zurück in Queue (pending) — jetzt Run starten.`)
      queueStatsQuery.refetch()
      bbStatusQuery.refetch()
    },
    onError: (err) => setNotice(`Requeue-Fehler: ${readableError(err)}`),
  })

  const syncMutation = useMutation({
    mutationFn: () =>
      finanzenApi.payments.syncBb({
        full_backfill: fullBackfill,
        date_from: dateFrom || undefined,
      }),
    onSuccess: (data) => {
      setSyncResult(data)
      const pending = queueStatsQuery.data?.pending ?? bbStatusQuery.data?.pending ?? 0
      const msg = syncInterpretationMessage(data, pending)
      setNotice(msg || `BB Sync: ${data.seen ?? 0} gesehen, ${data.inserted ?? 0} neu`)
      queueStatsQuery.refetch()
      bbStatusQuery.refetch()
    },
    onError: (err) => {
      setNotice(`Sync-Fehler: ${readableError(err)}`)
      setSyncResult({ error: readableError(err) })
    },
  })

  const preflightMutation = useMutation({
    mutationFn: () => finanzenApi.payments.syncBb({ dry_run: true }),
    onSuccess: (data) => setNotice(`BB Preflight OK — ${data.seen ?? 0} Transaktionen im Fenster.`),
    onError: (err) => setNotice(`BB Preflight fehlgeschlagen: ${readableError(err)}`),
  })

  const startMutation = useMutation({
    mutationFn: () =>
      finanzenApi.payments.startRun({
        ...filterParams,
        top: BATCH_RUN_TOP,
      }),
    onSuccess: (data) => {
      setRunId(data.run_id)
      setOfferRunAfterRequeue(false)
      setUserEditsById({})
      setSelectedIds([])
      setBatchStatusOpen(true)
      setNotice(`Run gestartet — ${data.pending_before_run} Zahlungen in Queue (max. ${BATCH_RUN_TOP}).`)
    },
    onError: (err) => setNotice(`Run-Fehler: ${readableError(err)}`),
  })

  const runQuery = useQuery({
    queryKey: ['payments-run', runId],
    queryFn: () => finanzenApi.payments.getRun(runId),
    enabled: Boolean(runId),
    refetchInterval: (query) => (runId && shouldPollPaymentsRun(query.state.data?.status) ? 1500 : false),
  })

  const liveLogQuery = useQuery({
    queryKey: ['payments-run-live-log', runId],
    queryFn: () => finanzenApi.payments.liveLog(runId, { limit: STAGE_LIST_LIMIT }),
    enabled: Boolean(runId),
    refetchInterval: (query) => {
      if (!runId) return false
      const status = runQuery.data?.status ?? query.state.data?.status
      return shouldPollPaymentsRun(status) ? 1500 : false
    },
  })

  const progressQuery = useQuery({
    queryKey: ['payments-run-progress', runId],
    queryFn: () => finanzenApi.payments.runProgress(runId),
    enabled: Boolean(runId),
    refetchInterval: () => (runId && shouldPollPaymentsRun(runQuery.data?.status) ? 1500 : false),
  })

  const stagedBacklogQuery = useQuery({
    queryKey: ['payments-stage-staged-backlog', runId],
    queryFn: () => finanzenApi.payments.listStageItems({ limit: STAGE_LIST_LIMIT, run_id: runId }),
    enabled: Boolean(runId)
      && (liveLogQuery.data?.items?.length ?? 0) === 0
      && String(runQuery.data?.status || '') === 'paused',
    staleTime: 60_000,
    refetchInterval: false,
  })

  const activeRunsQuery = useQuery({
    queryKey: ['payments-active-runs'],
    queryFn: () => finanzenApi.payments.listActiveRuns(),
    refetchInterval: 5000,
  })

  const reconnectCandidateQuery = useQuery({
    queryKey: ['payments-reconnect-candidate'],
    queryFn: () => finanzenApi.payments.reconnectCandidate(),
    enabled: !runId,
    staleTime: 15_000,
  })

  const cancelRunMutation = useMutation({
    mutationFn: (id) => finanzenApi.payments.cancelRun(id),
    onSuccess: () => {
      setNotice('Run gestoppt.')
      runQuery.refetch()
      liveLogQuery.refetch()
      progressQuery.refetch()
      activeRunsQuery.refetch()
    },
    onError: (err) => setNotice(`Run stoppen fehlgeschlagen: ${readableError(err)}`),
  })

  const cancelRunningRunsMutation = useMutation({
    mutationFn: () => finanzenApi.payments.cancelRunningRuns(),
    onSuccess: (data) => {
      setNotice(`${data.cancelled ?? 0} Run(s) beendet.`)
      runQuery.refetch()
      liveLogQuery.refetch()
      activeRunsQuery.refetch()
    },
    onError: (err) => setNotice(`Runs beenden fehlgeschlagen: ${readableError(err)}`),
  })

  const pauseRunMutation = useMutation({
    mutationFn: (id) => finanzenApi.payments.pauseRun(id),
    onSuccess: () => {
      runQuery.refetch()
      progressQuery.refetch()
    },
  })

  const resumeRunMutation = useMutation({
    mutationFn: (id) => finanzenApi.payments.resumeRun(id),
    onSuccess: () => {
      runQuery.refetch()
      progressQuery.refetch()
    },
  })

  const runControlsBusy =
    cancelRunMutation.isPending
    || cancelRunningRunsMutation.isPending
    || pauseRunMutation.isPending
    || resumeRunMutation.isPending

  useEffect(() => {
    if (runId) return
    const active = (activeRunsQuery.data?.runs || [])[0]
    if (active?.run_id) {
      setRunId(active.run_id)
      setBatchStatusOpen(true)
      setNotice(`Laufender Run wieder verbunden (${active.status}).`)
      return
    }
    const candidate = reconnectCandidateQuery.data
    if (candidate?.run_id) {
      setRunId(candidate.run_id)
      setBatchStatusOpen(true)
      const pending = candidate.pending_commit ?? 0
      setNotice(
        pending > 0
          ? `Run wieder verbunden (${candidate.status}) — ${pending} Zahlung(en) commit-bereit.`
          : `Run wieder verbunden (${candidate.status}).`,
      )
    }
  }, [activeRunsQuery.data, reconnectCandidateQuery.data, runId, setBatchStatusOpen])

  const activeRunStatus = runQuery.data?.status ?? liveLogQuery.data?.status
  const activeRunCount = activeRunsQuery.data?.count ?? 0

  const handleStopRun = useCallback(() => {
    if (!runId) {
      cancelRunningRunsMutation.mutate()
      return
    }
    cancelRunMutation.mutate(runId)
  }, [runId, cancelRunMutation, cancelRunningRunsMutation])

  const patchMutation = useMutation({
    mutationFn: ({ itemId, payload }) => finanzenApi.payments.updateStageItem(itemId, payload),
    onMutate: ({ itemId, payload }) => {
      const idKey = String(itemId)
      const patchFields = {}
      for (const key of PAYMENT_USER_EDIT_FIELDS) {
        if (Object.prototype.hasOwnProperty.call(payload || {}, key)) {
          patchFields[key] = payload[key]
        }
      }
      if (Object.keys(patchFields).length === 0) return
      setUserEditsById((prev) => ({
        ...prev,
        [idKey]: { fields: { ...(prev[idKey]?.fields || {}), ...patchFields } },
      }))
    },
    onSuccess: (data, vars) => {
      const idKey = String(vars?.itemId || data?.id || '')
      const patchedKeys = Object.keys(vars?.payload || {})
      if (idKey && patchedKeys.length > 0) {
        setUserEditsById((prev) => {
          const previousFields = prev[idKey]?.fields || {}
          const merged = { ...previousFields }
          for (const key of PAYMENT_USER_EDIT_FIELDS) {
            if (!patchedKeys.includes(key)) continue
            if (data && Object.prototype.hasOwnProperty.call(data, key)) {
              merged[key] = data[key]
            }
          }
          return { ...prev, [idKey]: { fields: merged } }
        })
      }
      liveLogQuery.refetch()
    },
    onError: (err) => setNotice(`Patch-Fehler: ${readableError(err)}`),
  })

  const reclassifyMutation = useMutation({
    mutationFn: (itemId) => finanzenApi.payments.reclassifyStageItem(itemId),
    onSuccess: () => liveLogQuery.refetch(),
    onError: (err) => setNotice(`Reclassify-Fehler: ${readableError(err)}`),
  })

  const linkCsvMutation = useMutation({
    mutationFn: ({ referenceId, queueId }) => finanzenApi.payments.linkCsv({ reference_id: referenceId, queue_id: queueId }),
    onSuccess: (_, vars) => {
      setNotice('CSV↔BB manuell verknüpft — Matching wird neu berechnet.')
      if (vars?.stageItemId) reclassifyMutation.mutate(vars.stageItemId)
      else liveLogQuery.refetch()
      queueStatsQuery.refetch()
    },
    onError: (err) => setNotice(`CSV-Verknüpfung fehlgeschlagen: ${readableError(err)}`),
  })

  const rematchCsvMutation = useMutation({
    mutationFn: () => finanzenApi.payments.rematchCsvUnmatched(),
    onSuccess: (data) => {
      setNotice(`CSV Cross-Match: ${data.newly_matched} neu verknüpft, ${data.enriched} angereichert, ${data.still_unmatched} offen.`)
      queueStatsQuery.refetch()
      liveLogQuery.refetch()
    },
    onError: (err) => setNotice(`CSV-Rematch fehlgeschlagen: ${readableError(err)}`),
  })

  const reclassifyBatchMutation = useMutation({
    mutationFn: (itemIds) => finanzenApi.payments.reclassifyBatch(itemIds),
    onSuccess: (data) => {
      setNotice(`Reclassify: ${data.total} Zeilen neu berechnet.`)
      liveLogQuery.refetch()
    },
    onError: (err) => setNotice(`Bulk-Reclassify: ${readableError(err)}`),
  })

  const reclassifyRunAllMutation = useMutation({
    mutationFn: (activeRunId) => finanzenApi.payments.reclassifyRunAll(activeRunId),
    onSuccess: (data) => {
      setNotice(
        `Run neu berechnet: ${data.reclassified}/${data.total} Zeilen`
        + (data.skipped_manual ? ` (${data.skipped_manual} manual übersprungen)` : ''),
      )
      liveLogQuery.refetch()
    },
    onError: (err) => setNotice(`Run-Reclassify: ${readableError(err)}`),
  })

  const rawItems = useMemo(() => {
    if (!runId) return []
    const liveItems = (liveLogQuery.data?.items || []).slice(-STAGE_LIST_LIMIT)
    const runStatusLocal = runQuery.data?.status ?? liveLogQuery.data?.status
    const isRunning = runStatusLocal === 'running'
    const backlogRows = (!isRunning && liveItems.length === 0 && runStatusLocal === 'paused')
      ? (stagedBacklogQuery.data?.items || []).filter((row) => String(row.run_id || '') === String(runId))
      : []
    return liveItems.length ? liveItems : backlogRows
  }, [runId, liveLogQuery.data?.items, liveLogQuery.data?.status, runQuery.data?.status, stagedBacklogQuery.data?.items])

  const items = useMemo(() => {
    const merged = rawItems
      .filter((row) => !dismissedStageIds.includes(String(row.id)))
      .map((row) => mergePaymentRowWithEdits(row, userEditsById[row.id]))
    if (matchingFilter === 'all') return merged
    return merged.filter((row) => row.matching_status === matchingFilter)
  }, [rawItems, userEditsById, matchingFilter, dismissedStageIds])

  const visibleItemIds = useMemo(() => items.map((row) => row.id), [items])
  const allVisibleSelected = visibleItemIds.length > 0
    && visibleItemIds.every((id) => selectedIds.includes(id))
  const someVisibleSelected = visibleItemIds.some((id) => selectedIds.includes(id)) && !allVisibleSelected
  const selectAllRef = useRef(null)

  useEffect(() => {
    if (selectAllRef.current) {
      selectAllRef.current.indeterminate = someVisibleSelected
    }
  }, [someVisibleSelected, allVisibleSelected, visibleItemIds.length])

  const toggleSelectAllVisible = useCallback((checked) => {
    setSelectedIds((prev) => {
      if (checked) {
        return [...new Set([...prev, ...visibleItemIds])]
      }
      const visible = new Set(visibleItemIds)
      return prev.filter((id) => !visible.has(id))
    })
  }, [visibleItemIds])

  const eligibleIds = useMemo(
    () => items.filter((row) => row.commit_eligible).map((row) => row.id),
    [items],
  )
  const selectedCommitIds = useMemo(() => {
    const selected = new Set(selectedIds.map(String))
    return items
      .filter((row) => selected.has(String(row.id)) && row.commit_eligible)
      .map((row) => row.id)
  }, [items, selectedIds])
  const selectedBlockedCount = Math.max(0, selectedIds.length - selectedCommitIds.length)
  const queueStats = queueStatsQuery.data
  const progress = progressQuery.data
  const runStatus = activeRunStatus || liveLogQuery.data?.status
  const commitEnabled = Boolean(queueStats?.commit_enabled)
  const pendingCount = queueStats?.pending ?? 0

  const entityLists = {
    contractors: contractorsQuery.data,
    suppliers: suppliersQuery.data,
    customers: customersQuery.data,
    mandants: mandantsQuery.data,
    otherContacts: otherContactsQuery.data,
    finanzamtOffices: finanzamtOfficesQuery.data,
  }
  const contactLists = {
    contractorContacts: contractorContactsQuery.data,
    customerContacts: customerContactsQuery.data,
    supplierContacts: supplierContactsQuery.data,
    mandantContacts: mandantContactsQuery.data,
  }
  const postingAccountOptions = useMemo(
    () => buildPostingAccountOptions(postingAccountsQuery.data),
    [postingAccountsQuery.data],
  )

  const currentProcessingQueueId =
    progress?.current_row?.queue_id ?? liveLogQuery.data?.currently_processing_queue_id ?? null
  const progressPct = progress?.total_seen
    ? Math.round(((progress?.cursor_index || 0) / progress.total_seen) * 100)
    : 0

  const batchPanelNode = useMemo(
    () => (
      <PaymentsBatchStatusPanel
        runId={runId}
        runStatus={runStatus}
        queueStats={queueStats}
        progress={progress}
        progressPct={progressPct}
        liveLog={liveLogQuery.data}
        items={items}
        queueErrors={queueErrorsQuery.data}
        currentProcessingQueueId={currentProcessingQueueId}
        batchRunTop={BATCH_RUN_TOP}
        stageListLimit={STAGE_LIST_LIMIT}
        activeRunCount={activeRunCount}
        runControlsBusy={runControlsBusy}
        onStopRun={handleStopRun}
        onPauseRun={() => runId && pauseRunMutation.mutate(runId)}
        onResumeRun={() => runId && resumeRunMutation.mutate(runId)}
        onCancelAllRunning={() => cancelRunningRunsMutation.mutate()}
      />
    ),
    [
      runId,
      runStatus,
      queueStats,
      progress,
      progressPct,
      liveLogQuery.data,
      items,
      queueErrorsQuery.data,
      currentProcessingQueueId,
      activeRunCount,
      runControlsBusy,
      handleStopRun,
    ],
  )

  useEffect(() => {
    if (!runId) {
      prevRunStatusRef.current = null
      return
    }
    const prev = prevRunStatusRef.current
    const next = activeRunStatus || null
    if (prev === 'running' && next && next !== 'running') {
      liveLogQuery.refetch()
      progressQuery.refetch()
      runQuery.refetch()
    }
    prevRunStatusRef.current = next
  }, [runId, activeRunStatus, liveLogQuery, progressQuery, runQuery])

  useEffect(() => {
    if (!expandedId) return
    if (bundleByItemId[expandedId] !== undefined) return
    let cancelled = false
    setBundleLoadingId(expandedId)
    finanzenApi.payments
      .classificationBundle(expandedId)
      .then((data) => {
        if (!cancelled) setBundleByItemId((prev) => ({ ...prev, [expandedId]: data }))
      })
      .catch(() => {
        if (!cancelled) setBundleByItemId((prev) => ({ ...prev, [expandedId]: null }))
      })
      .finally(() => {
        if (!cancelled) setBundleLoadingId(null)
      })
    return () => {
      cancelled = true
    }
  }, [expandedId, bundleByItemId])

  useEffect(() => {
    setBatchStatusSummary({
      kind: 'payments',
      runStatus: runStatus || 'idle',
      runId: runId || '—',
      pending: queueStats?.pending ?? '—',
      staged: queueStats?.staged ?? '—',
      error: queueStats?.error ?? '—',
      processed: liveLogQuery.data?.total_inserted ?? 0,
      selected: selectedIds.length,
      selectedCommitReady: selectedCommitIds.length,
      commitReady: eligibleIds.length,
      current: progress?.current_row?.counterparty_name || '—',
      lastError: liveLogQuery.data?.last_error || queueStats?.last_sync_error || '—',
    })
  }, [
    setBatchStatusSummary,
    runStatus,
    runId,
    queueStats?.pending,
    queueStats?.staged,
    queueStats?.error,
    queueStats?.last_sync_error,
    liveLogQuery.data?.total_inserted,
    liveLogQuery.data?.last_error,
    progress?.current_row?.counterparty_name,
    selectedIds.length,
    selectedCommitIds.length,
    eligibleIds.length,
  ])

  useEffect(() => {
    if (runId && rawItems.length > 0) {
      setEntityListsRequested(true)
    }
  }, [runId, rawItems.length])

  const patchRow = useCallback(
    (itemId, payload) => {
      patchMutation.mutate({ itemId, payload })
    },
    [patchMutation],
  )

  const openPaymentCreateForm = useCallback((row, action) => {
    requestEntityLists()
    const stageRow = paymentRowAsStageRow(row)
    const suggestion = paymentPrefillSuggestion(row)
    setCreateEntityForm({
      rowId: row.id,
      action,
      values: defaultCreateEntityValues(action, stageRow, suggestion),
    })
  }, [requestEntityLists])

  const handlePaymentWorkspaceAction = useCallback((row, { action_type: actionType, payload }) => {
    if (actionType === 'link_entity') {
      if (!row.entity_kind || !row.entity_id) {
        setNotice('Entität zuerst in Matching wählen (Typ + Prematch).')
        return
      }
      patchRow(row.id, { entity_kind: row.entity_kind, entity_id: row.entity_id })
      setNotice('Entität verknüpft.')
    }
  }, [patchRow])

  const submitPaymentCreateEntityForm = useCallback(async () => {
    if (!createEntityForm) return
    const row = items.find((it) => String(it.id) === String(createEntityForm.rowId))
    if (!row) {
      setNotice('Stage-Zeile nicht gefunden.')
      return
    }
    const stageRow = paymentRowAsStageRow(row)
    const v = createEntityForm.values || {}
    const action = createEntityForm.action
    try {
      if (action === 'create_other_contact') {
        const email = String(v.email || '').trim()
        if (!email) {
          setNotice('E-Mail für sonstigen Kontakt erforderlich.')
          return
        }
        const result = await formsApi.submit('other_contact_data', {
          context: { scope: 'payments_stage', target_id: row.id, extra: { prefill: v } },
          payload: {
            email,
            firma: String(v.firma || '').trim() || null,
            contact_firstname: String(v.contact_firstname || '').trim() || null,
            contact_lastname: String(v.contact_lastname || '').trim() || null,
            notes: String(v.notes || '').trim() || null,
          },
        })
        const step = (result?.steps || []).find((entry) => entry.status === 'ok') || result?.steps?.[0]
        if (step?.entity_id) {
          patchRow(row.id, {
            entity_kind: 'other_contact',
            entity_id: step.entity_id,
            prematch_contact_label: v.firma || v.contact_lastname || email,
          })
        }
        setCreateEntityForm(null)
        setNotice('Sonstiger Kontakt angelegt und verknüpft — bitte Bank prüfen/anlegen.')
        return
      }
      const payload = buildCreateEntitySubmitPayload(action, v, stageRow)
      if (action === 'create_subunternehmer') {
        const created = await contractorsApi.create(payload)
        patchRow(row.id, { entity_kind: 'subunternehmer', entity_id: created.id })
      } else if (action === 'create_lieferant') {
        const created = await suppliersApi.create(payload)
        patchRow(row.id, { entity_kind: 'lieferant', entity_id: created.id })
      } else if (action === 'create_kunde') {
        const created = await customersApi.create(payload)
        patchRow(row.id, { entity_kind: 'kunde', entity_id: created.id })
      } else if (action === 'create_mandant') {
        const created = await mandantsApi.create(payload)
        patchRow(row.id, { entity_kind: 'mandant', entity_id: created.id })
      } else if (action === 'create_kundenkontakt') {
        const created = await customerContactsApi.create(payload)
        patchRow(row.id, {
          entity_kind: 'kunde',
          entity_id: payload.customer_id,
          prematch_contact_id: created.id,
          prematch_contact_label: [created.first_name, created.last_name].filter(Boolean).join(' '),
        })
      } else if (action === 'create_lieferantenkontakt') {
        const created = await supplierContactsApi.create(payload)
        patchRow(row.id, {
          entity_kind: 'lieferant',
          entity_id: payload.supplier_id,
          prematch_contact_id: created.id,
          prematch_contact_label: [created.first_name, created.last_name].filter(Boolean).join(' '),
        })
      } else if (action === 'create_subunternehmerkontakt') {
        const created = await contractorContactsApi.create(payload)
        patchRow(row.id, {
          entity_kind: 'subunternehmer',
          entity_id: payload.contractor_id,
          prematch_contact_id: created.id,
          prematch_contact_label: [created.first_name, created.last_name].filter(Boolean).join(' '),
        })
      }
      setCreateEntityForm(null)
      setNotice('Entität/Kontakt angelegt und verknüpft.')
    } catch (err) {
      setNotice(`Anlegen fehlgeschlagen: ${readableError(err)}`)
    }
  }, [createEntityForm, items, patchRow])

  const applyCandidate = useCallback(
    (row) => {
      const sel = candidateByItemId[row.id]
      if (!sel?.cand) return
      const payload = { entity_kind: sel.cand.kind, entity_id: sel.cand.id }
      if (sel.cand.bank_account_id) payload.bank_account_id = sel.cand.bank_account_id
      if (sel.cand.source === 'invoice_reference' && sel.cand.invoice_id) {
        payload.invoice_id = sel.cand.invoice_id
      } else {
        payload.invoice_id = null
      }
      patchRow(row.id, payload)
    },
    [candidateByItemId, patchRow],
  )

  const runSequentialCommit = useCallback(
    async (itemIds, { dryRun = false, runIdOverride = null } = {}) => {
      const effectiveRunId = runIdOverride || runId
      if (commitInFlightRef.current) return
      if (!effectiveRunId) {
        setNotice('Kein Run verbunden — bitte Run starten oder Seite neu laden (Wiederverbindung).')
        return
      }
      if (!commitEnabled && !dryRun) {
        setNotice('Commit deaktiviert (PAYMENTS_COMMIT_ENABLED=false).')
        return
      }
      const ids = [...itemIds].map(String).filter(Boolean).slice(0, STAGE_LIST_LIMIT)
      if (!ids.length) return
      commitInFlightRef.current = true
      const labelById = new Map(items.map((r) => [String(r.id), r.counterparty_name || r.bb_external_id]))
      setCommitProgress({
        open: true,
        dryRun,
        total: ids.length,
        done: 0,
        failed: 0,
        items: ids.map((id) => ({ id, label: labelById.get(id) || id, status: 'pending', message: '' })),
      })
      let failed = 0
      for (let i = 0; i < ids.length; i += 1) {
        const id = ids[i]
        setCommitProgress((prev) => ({
          ...prev,
          items: prev.items.map((it) => (it.id === id ? { ...it, status: 'running' } : it)),
        }))
        try {
          const data = await finanzenApi.payments.commitBatch(effectiveRunId, [id], { dryRun })
          const result = data.item_results?.[0]
          const ok = dryRun
            ? result?.status === 'would_commit'
            : result?.status === 'committed' || result?.status === 'already_committed'
          if (!ok) failed += 1
          if (!dryRun && (result?.status === 'committed' || result?.status === 'already_committed')) {
            setDismissedStageIds((prev) => (prev.includes(id) ? prev : [...prev, id]))
          }
          if (!dryRun && isPaymentCommitItemMissingError(result?.message)) {
            setDismissedStageIds((prev) => (prev.includes(id) ? prev : [...prev, id]))
          }
          setCommitProgress((prev) => ({
            ...prev,
            done: i + 1,
            failed,
            items: prev.items.map((it) =>
              it.id === id
                ? {
                    ...it,
                    status: ok ? 'done' : 'failed',
                    message: ok
                      ? (result?.status === 'already_committed' ? `bereits erfasst — ${result.message}` : (result?.message || ''))
                      : (isPaymentCommitItemMissingError(result?.message)
                        ? paymentCommitItemMissingMessage()
                        : (result?.message || data.errors?.[0] || 'Commit fehlgeschlagen')),
                  }
                : it,
            ),
          }))
        } catch (err) {
          failed += 1
          const errMsg = readableError(err)
          if (isPaymentCommitItemMissingError(errMsg)) {
            setDismissedStageIds((prev) => (prev.includes(id) ? prev : [...prev, id]))
          }
          setCommitProgress((prev) => ({
            ...prev,
            done: i + 1,
            failed,
            items: prev.items.map((it) =>
              it.id === id
                ? {
                    ...it,
                    status: 'failed',
                    message: isPaymentCommitItemMissingError(errMsg) ? paymentCommitItemMissingMessage() : errMsg,
                  }
                : it,
            ),
          }))
        }
      }
      commitInFlightRef.current = false
      if (!dryRun) {
        liveLogQuery.refetch()
        queueStatsQuery.refetch()
      }
      setNotice(
        dryRun
          ? `Dry-Run abgeschlossen: ${ids.length - failed}/${ids.length} würden committet.`
          : failed > 0
            ? `Commit abgeschlossen: ${ids.length - failed}/${ids.length} übernommen, ${failed} Fehler — Details im Fortschrittsdialog.`
            : `Commit abgeschlossen: ${ids.length}/${ids.length} übernommen.`,
      )
    },
    [runId, items, liveLogQuery, queueStatsQuery, commitEnabled],
  )

  return (
    <div className="flex flex-col gap-6">
      {runId && batchStatusOpen && (
        <aside className="fixed right-4 top-24 z-40 h-[calc(100vh-7rem)] w-[28vw] min-w-[320px] max-w-[520px] overflow-y-auto rounded border border-border-glow/50 bg-bg-base/95 p-3 shadow-2xl">
          {batchPanelNode}
        </aside>
      )}
      {!runId && activeRunCount > 0 && batchStatusOpen && (
        <aside className="fixed right-4 top-24 z-40 w-[28vw] min-w-[320px] max-w-[520px] rounded border border-danger/40 bg-bg-base/95 p-3 shadow-2xl">
          <p className="text-xs text-danger">{activeRunCount} laufende Run(s) — bitte verbinden oder beenden.</p>
          <button
            type="button"
            className="mt-2 rounded border border-danger/60 bg-danger/10 px-3 py-1.5 text-[10px] uppercase text-danger"
            disabled={runControlsBusy}
            onClick={() => cancelRunningRunsMutation.mutate()}
          >
            Alle Runs beenden
          </button>
        </aside>
      )}
      <header>
        <p className="text-xs uppercase tracking-[0.32em] text-text-muted">
          <Link to="/inbox" className="hover:text-text-primary">Import / Inbox</Link>
          {' / Zahlungen'}
        </p>
        <h1 className="mt-2 font-display text-3xl tracking-[0.16em] uppercase">Bankzahlungen importieren (BB)</h1>
        <p className="mt-2 text-sm text-text-muted">
          Alle BB-Kontobewegungen → Queue → Live-Verarbeitung (max. {STAGE_LIST_LIMIT}) → Entität/Bank manuell zuordnen.
          {' '}
          <Link to="/finanzen/zahlungen" className="underline hover:text-text-primary">Zur Zahlungsliste</Link>
          {' · '}
          <span className="text-text-faint">Batch-Status: ⚙ oben rechts ein-/ausblenden</span>
        </p>
      </header>

      {notice && (
        <p className={`rounded border px-4 py-3 text-sm ${notice.includes('Fehler') || notice.includes('fehlgeschlagen') ? 'border-danger/40 text-danger' : 'border-border-glow/40 text-text-muted'}`}>
          {notice}
        </p>
      )}

      <section className="askb-card p-5">
        <p className="text-xs uppercase tracking-[0.2em] text-text-muted">Diagnose — BB &amp; Queue</p>
        {bbStatusQuery.isLoading && <p className="mt-2 text-sm text-text-muted">Lade BB-Status…</p>}
        {bbStatusQuery.data && (
          <div className="mt-3 space-y-2 text-sm">
            <div className="flex flex-wrap gap-4">
              <span>
                BB erreichbar:{' '}
                <strong className={bbStatusQuery.data.bb_reachable ? 'text-success' : 'text-danger'}>
                  {bbStatusQuery.data.bb_reachable ? 'ja' : 'nein'}
                </strong>
              </span>
              <span>BB zuletzt gesehen: <strong>{bbStatusQuery.data.last_seen || '—'}</strong></span>
              <span>In Zahlungen-DB: <strong>{bbStatusQuery.data.payments_db_count ?? bbStatusQuery.data.committed}</strong></span>
              <span>Noch offen: <strong>{bbStatusQuery.data.work_queue_open ?? (bbStatusQuery.data.pending + bbStatusQuery.data.staged + bbStatusQuery.data.error)}</strong></span>
            </div>
            <div className="flex flex-wrap gap-4 text-text-muted">
              <span>Pending: <strong className="text-text-primary">{bbStatusQuery.data.pending}</strong></span>
              <span>Staged: <strong className="text-text-primary">{bbStatusQuery.data.staged}</strong></span>
              <span>Error: <strong className="text-text-primary">{bbStatusQuery.data.error}</strong></span>
              <span>Queue historisch: <strong>{bbStatusQuery.data.queue_total}</strong></span>
            </div>
            {(bbStatusQuery.data.last_seen > 0 || bbStatusQuery.data.last_sync_at) && (
              <p className="text-text-muted">
                Letzter Sync: {bbStatusQuery.data.last_sync_at ? String(bbStatusQuery.data.last_sync_at).slice(0, 19) : '—'}
                {bbStatusQuery.data.last_seen > 0 ? ` · zuletzt ${bbStatusQuery.data.last_seen} BB-Zeilen gesehen` : ''}
                {bbStatusQuery.data.last_inserted > 0 ? ` · ${bbStatusQuery.data.last_inserted} neu` : ''}
              </p>
            )}
            {syncResult && !syncResult.error && (
              <p className="rounded border border-border-glow/40 bg-bg-base/40 px-3 py-2 text-text-primary">
                {syncInterpretationMessage(syncResult, bbStatusQuery.data.pending)}
              </p>
            )}
            {bbStatusQuery.data.bb_error && (
              <p className="rounded border border-danger/40 bg-danger/10 px-3 py-2 text-danger">
                BB-Fehler: {bbStatusQuery.data.bb_error}
              </p>
            )}
            {bbStatusQuery.data.last_sync_error && !bbStatusQuery.data.bb_error && (
              <p className="rounded border border-warning/40 bg-warning/10 px-3 py-2 text-warning">
                Letzter Sync-Fehler: {bbStatusQuery.data.last_sync_error}
              </p>
            )}
            {!runId && bbStatusQuery.data.pending > 0 && (
              <p className="text-text-muted">
                {bbStatusQuery.data.pending} Buchungen warten — „Queue verarbeiten“ starten (Live-Log wächst Buchung für Buchung).
              </p>
            )}
            {!runId && bbStatusQuery.data.pending === 0 && bbStatusQuery.data.staged > 0 && (
              <p className="text-amber-100">
                Keine pending Buchungen — {bbStatusQuery.data.staged} bereits klassifiziert (staged). Zuerst Requeue, dann Run.
              </p>
            )}
          </div>
        )}
      </section>

      <section className="askb-card p-5">
        <p className="text-xs uppercase tracking-[0.2em] text-text-muted">Queue-Stand</p>
        {queueStatsQuery.isLoading && <p className="mt-2 text-sm text-text-muted">Lade Queue…</p>}
        {queueStats && (
          <div className="mt-2 flex flex-wrap gap-4 text-sm">
              <span>Noch offen: <strong>{queueStats.work_queue_open ?? (queueStats.pending + queueStats.staged + queueStats.error)}</strong></span>
              <span>In Zahlungen-DB: <strong>{queueStats.payments_db_count ?? queueStats.committed}</strong></span>
              <span>Pending: <strong>{queueStats.pending}</strong></span>
              <span>Staged: <strong>{queueStats.staged}</strong></span>
              <span>Error: <strong>{queueStats.error}</strong></span>
              {queueStats.csv_total > 0 && (
                <>
                  <span className="text-text-muted">
                    CSV↔BB: <strong>{queueStats.csv_matched_bb}</strong>/{queueStats.csv_total} verknüpft
                    {queueStats.csv_unmatched > 0 ? ` · ${queueStats.csv_unmatched} CSV offen` : ''}
                    {queueStats.bb_without_csv_match > 0 ? ` · ${queueStats.bb_without_csv_match} BB ohne CSV` : ''}
                  </span>
                  {(queueStats.csv_unmatched > 0 || queueStats.bb_without_csv_match > 0) && (
                    <button
                      type="button"
                      className="rounded border border-border-glow/60 px-2 py-0.5 text-[11px] uppercase tracking-wide"
                      disabled={rematchCsvMutation.isPending}
                      onClick={() => rematchCsvMutation.mutate()}
                    >
                      CSV Cross-Match neu
                    </button>
                  )}
                </>
              )}
              {queueStats.last_synced_at && (
                <span className="text-text-muted">Letzter Sync: {String(queueStats.last_synced_at).slice(0, 19)}</span>
              )}
            </div>
        )}
        {pendingCount === 0 && queueStats?.staged > 0 && (
          <div className="mt-3 flex flex-wrap items-center gap-3 rounded border border-amber-400/50 bg-amber-400/15 px-4 py-3">
            <p className="text-sm text-amber-50">
              <strong>{queueStats.staged} BB-Zahlungen</strong> sind klassifiziert (staged), aber nicht mehr pending — Run ist blockiert.
              Live-Log zeigt nur den aktuellen Run (max. {BATCH_RUN_TOP}).
            </p>
            <button
              type="button"
              className="askb-button-primary px-4 py-2 text-xs uppercase tracking-[0.16em]"
              onClick={() => requeueMutation.mutate()}
              disabled={requeueMutation.isPending}
            >
              {queueStats.staged} staged → Queue zurücksetzen
            </button>
          </div>
        )}
        {offerRunAfterRequeue && pendingCount > 0 && !runId && (
          <div className="mt-3 flex flex-wrap items-center gap-3 rounded border border-success/40 bg-success/10 px-4 py-3">
            <p className="text-sm text-success">Requeue erfolgreich — {pendingCount} pending. Jetzt Run starten.</p>
            <button
              type="button"
              className="askb-button-primary px-4 py-2 text-xs uppercase tracking-[0.16em]"
              onClick={() => startMutation.mutate()}
              disabled={startMutation.isPending}
            >
              Queue verarbeiten ({Math.min(pendingCount, BATCH_RUN_TOP)})
            </button>
          </div>
        )}
        {pendingCount === 0 && !queueStats?.staged && !queueStatsQuery.isLoading && (
          <p className="mt-2 text-sm text-danger">Queue ist leer — BB-Sync ausführen (Vollimport aktivieren wenn historische Buchungen fehlen).</p>
        )}
      </section>

      <section className="askb-card p-5">
        <p className="text-xs uppercase tracking-[0.2em] text-text-muted">Schritt 1 — BB synchronisieren</p>
        <label className="mt-3 flex items-center gap-2 text-sm">
          <input type="checkbox" checked={fullBackfill} onChange={(e) => setFullBackfill(e.target.checked)} />
          Vollimport ab 2025-01-01 (historische Bankbuchungen)
        </label>
        <div className="mt-3 flex flex-wrap gap-2">
          <button type="button" className="rounded border border-border-glow px-4 py-2 text-xs uppercase tracking-[0.16em]" onClick={() => preflightMutation.mutate()} disabled={preflightMutation.isPending}>
            BB Preflight
          </button>
          <button type="button" className="rounded border border-border-glow px-4 py-2 text-xs uppercase tracking-[0.16em]" onClick={() => syncMutation.mutate()} disabled={syncMutation.isPending}>
            BB Banktransaktionen holen
          </button>
        </div>
        {syncResult && !syncResult.error && (
          <p className="mt-2 text-xs text-text-muted">
            {syncResult.date_from} → {syncResult.date_to}: {syncInterpretationMessage(syncResult, queueStats?.pending ?? 0)}
          </p>
        )}
      </section>

      <section className="askb-card p-5">
        <p className="text-xs uppercase tracking-[0.2em] text-text-muted">Schritt 2 — Filter & Run (max. {BATCH_RUN_TOP})</p>
        <div className="mt-3 grid gap-3 md:grid-cols-5">
          <select className="askb-input" value={mandantId} onChange={(e) => setMandantId(e.target.value)}>
            <option value="">Alle Mandanten</option>
            {(mandantsQuery.data || []).map((m) => (
              <option key={m.id} value={m.id}>{m.company_name}</option>
            ))}
          </select>
          <input className="askb-input" type="date" value={dateFrom} onChange={(e) => setDateFrom(e.target.value)} />
          <input className="askb-input" type="date" value={dateTo} onChange={(e) => setDateTo(e.target.value)} />
          <select className="askb-input" value={direction} onChange={(e) => setDirection(e.target.value)}>
            <option value="all">Alle Richtungen</option>
            <option value="inbound">Eingang</option>
            <option value="outbound">Ausgang</option>
          </select>
          <select className="askb-input" value={matchingFilter} onChange={(e) => setMatchingFilter(e.target.value)}>
            <option value="all">Alle (Live-Filter)</option>
            <option value="matched">Gematcht</option>
            <option value="needs_review">Prüfen</option>
            <option value="unmatched">Offen</option>
          </select>
        </div>
        <div className="mt-4 flex flex-wrap gap-2">
          <button
            type="button"
            className="askb-button-primary px-4 py-2 text-xs uppercase tracking-[0.16em]"
            onClick={() => startMutation.mutate()}
            disabled={startMutation.isPending || pendingCount === 0}
            title={pendingCount === 0 ? 'Queue leer' : ''}
          >
            Queue verarbeiten ({Math.min(pendingCount, BATCH_RUN_TOP)} pending)
          </button>
          {runId && runStatus === 'running' && (
            <button type="button" className="rounded border border-border-glow px-3 py-2 text-xs uppercase" disabled={runControlsBusy} onClick={() => pauseRunMutation.mutate(runId)}>
              Pause
            </button>
          )}
          {runId && runStatus === 'paused' && (
            <button type="button" className="rounded border border-border-glow px-3 py-2 text-xs uppercase" disabled={runControlsBusy} onClick={() => resumeRunMutation.mutate(runId)}>
              Fortsetzen
            </button>
          )}
          {((runId && ['running', 'paused'].includes(runStatus || '')) || activeRunCount > 0) && (
            <button
              type="button"
              className="rounded border border-danger/60 bg-danger/10 px-3 py-2 text-xs uppercase text-danger"
              disabled={runControlsBusy}
              onClick={handleStopRun}
            >
              Run stoppen
            </button>
          )}
          {activeRunCount > 0 && (
            <button
              type="button"
              className="rounded border border-danger/40 px-3 py-2 text-xs uppercase text-danger"
              disabled={runControlsBusy}
              onClick={() => cancelRunningRunsMutation.mutate()}
            >
              Alle Runs beenden ({activeRunCount})
            </button>
          )}
          {runId && (
            <button
              type="button"
              className="rounded border border-border-glow px-3 py-2 text-xs uppercase"
              disabled={reclassifyRunAllMutation.isPending}
              onClick={() => reclassifyRunAllMutation.mutate(runId)}
            >
              Gesamtes Staging neu berechnen
            </button>
          )}
          {selectedIds.length > 0 && (
            <button type="button" className="rounded border border-border-glow px-3 py-2 text-xs uppercase" onClick={() => reclassifyBatchMutation.mutate(selectedIds)}>
              Matching neu ({selectedIds.length})
            </button>
          )}
          {runId && selectedIds.length > 0 && (
            <button
              type="button"
              className="rounded border border-border-strong bg-accent-soft px-4 py-2 text-xs uppercase disabled:cursor-not-allowed disabled:opacity-40"
              disabled={selectedCommitIds.length === 0}
              title={
                selectedCommitIds.length === 0
                  ? `${selectedIds.length} ausgewählt — keine Zeile commit-bereit`
                  : `${selectedCommitIds.length} commit-bereite Zeile(n) aus ${selectedIds.length} ausgewählten`
              }
              onClick={() => runSequentialCommit(selectedCommitIds)}
            >
              Stapel-Commit ({selectedCommitIds.length}
              {selectedBlockedCount > 0 ? `/${selectedIds.length}` : ''})
            </button>
          )}
        </div>
      </section>

      <section className="askb-card w-full overflow-x-auto p-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2 text-xs uppercase tracking-[0.16em] text-text-muted">
          <span>
            Stage-1 Live-Log · Run {runId || '—'} · Status {runStatus || '—'} · {items.length}/{STAGE_LIST_LIMIT} Zeilen
            {selectedIds.length > 0 && (
              <span className="ml-2 text-text-primary">
                · {selectedIds.length} ausgewählt
                {selectedCommitIds.length > 0 ? ` · ${selectedCommitIds.length} commit-bereit` : ' · keine commit-bereit'}
              </span>
            )}
            {runStatus === 'done' && items.length === 0 && liveLogQuery.data?.total_seen === 0 && (
              <span className="ml-2 text-danger">Run fertig — 0 Zahlungen verarbeitet (Queue war leer)</span>
            )}
          </span>
          {runId && ['running', 'paused'].includes(runStatus || '') && (
            <button
              type="button"
              className="rounded border border-danger/60 bg-danger/10 px-2 py-1 text-[10px] uppercase text-danger"
              disabled={runControlsBusy}
              onClick={handleStopRun}
            >
              Run stoppen
            </button>
          )}
        </div>
        <div className="w-full overflow-x-auto">
          <table className="w-full table-fixed border-collapse text-xs">
            <colgroup>
              <col className="w-[3%]" />
              <col className="w-[5%]" />
              <col className="w-[6%]" />
              <col className="w-[10%]" />
              <col className="w-[10%]" />
              <col className="w-[7%]" />
              <col className="w-[12%]" />
              <col className="w-[18%]" />
              <col className="w-[7%]" />
              <col className="w-[8%]" />
              <col className="w-[5%]" />
            </colgroup>
            <thead className="text-text-muted uppercase tracking-[0.16em]">
              <tr>
                <th className="border-b border-border-glow px-2 py-2 text-left">
                  <input
                    ref={selectAllRef}
                    type="checkbox"
                    checked={allVisibleSelected}
                    disabled={visibleItemIds.length === 0}
                    aria-label="Alle sichtbaren Zeilen auswählen"
                    title="Alle sichtbaren Zeilen auswählen"
                    onChange={(e) => toggleSelectAllVisible(e.target.checked)}
                  />
                </th>
                <th className="border-b border-border-glow px-2 py-2 text-left">Datum</th>
                <th className="border-b border-border-glow px-2 py-2 text-left">Betrag</th>
                <th className="border-b border-border-glow px-2 py-2 text-left">Absender</th>
                <th className="border-b border-border-glow px-2 py-2 text-left">Empfänger</th>
                <th className="border-b border-border-glow px-2 py-2 text-left">Bankverbindung</th>
                <th className="border-b border-border-glow px-2 py-2 text-left">Verwendungszweck</th>
                <th className="border-b border-border-glow px-2 py-2 text-left min-w-[280px]">Matching</th>
                <th className="border-b border-border-glow px-2 py-2 text-left">Status</th>
                <th className="border-b border-border-glow px-2 py-2 text-left">Offen für Commit</th>
                <th className="border-b border-border-glow px-2 py-2 text-left">Commit</th>
              </tr>
            </thead>
            <tbody>
              {items.map((row) => {
                const expanded = expandedId === row.id
                const bundle = bundleByItemId[row.id]
                const displayRow = {
                  ...row,
                  entity_kind: resolveRowEntityKind(row) || row.entity_kind,
                  entity_id: resolveRowEntityId(row) || row.entity_id,
                  entity_label: resolveRowEntityLabel(row) || row.entity_label,
                }
                const entityOpts = entityChoicesForRow(displayRow, entityLists, entityListsRequested || Boolean(displayRow.entity_id))
                const contactOpts = contactChoicesForRow(displayRow, contactLists, entityLists, entityListsRequested || Boolean(displayRow.entity_id))
                const selectedCandidateKey = candidateByItemId[row.id]?.key || ''
                const percents = paymentMatchPercents(row)
                const matchPercent = row.payment_matching_preview?.match_percent ?? percents.matchPercent
                const displayMatchQuality = matchPercent >= 90 ? 'green' : matchPercent >= 55 ? 'yellow' : 'red'
                const fieldStatus = resolvePaymentFieldStatus(displayRow)
                const parties = resolvePaymentParties(displayRow)
                const counterpartyHolder = resolveCounterpartyAccountHolder(displayRow)
                const counterpartySide = parties.senderIsOwn ? 'receiver' : 'sender'
                return (
                  <Fragment key={row.id}>
                    <tr
                      className={`cursor-pointer border-t border-border-glow/40 align-top ${expanded ? 'bg-accent/10' : 'hover:bg-bg-base/20'}`}
                      onClick={() => setExpandedId((prev) => (prev === row.id ? null : row.id))}
                    >
                      <td className="px-2 py-2" onClick={(e) => e.stopPropagation()}>
                        <input
                          type="checkbox"
                          checked={selectedIds.includes(row.id)}
                          onChange={(e) => {
                            setSelectedIds((prev) =>
                              e.target.checked ? [...prev, row.id] : prev.filter((id) => id !== row.id),
                            )
                          }}
                        />
                      </td>
                      <td className="px-2 py-2">{row.booking_date || '—'}</td>
                      <td className="px-2 py-2">{row.amount != null ? formatEuroDE(row.amount) : '—'}</td>
                      <td className="px-2 py-2">
                        <p className="text-text-primary" title={parties.sender}>
                          {clipText(parties.sender, 48)}
                        </p>
                        {parties.senderIsOwn && formatHouseAccountHint(displayRow) && (
                          <p className="mt-0.5 text-[10px] text-text-faint">
                            {formatHouseAccountHint(displayRow)}
                          </p>
                        )}
                        {!parties.senderIsOwn && counterpartySide === 'sender' && row.match_score != null && (
                          <p className="mt-0.5 text-[10px] text-text-faint">
                            {sourceLabel(row.match_source)} · Score {Math.round(Number(row.match_score) * 100)}%
                          </p>
                        )}
                        {!parties.senderIsOwn && counterpartySide === 'sender' && displayRow.entity_label && (
                          <p className="mt-0.5 text-[10px] text-text-faint">
                            Entität: {clipText(displayRow.entity_label, 32)}
                          </p>
                        )}
                        {!parties.senderIsOwn && counterpartySide === 'sender' && formatPrivateCounterpartyHint(displayRow) && (
                          <p className="mt-0.5 text-[10px] text-warning/90">
                            {formatPrivateCounterpartyHint(displayRow)}
                          </p>
                        )}
                        {!parties.senderIsOwn && counterpartySide === 'sender' && counterpartyHolder && (
                          <p className="mt-0.5 text-[10px] text-text-faint">
                            Kontoinhaber: {clipText(counterpartyHolder, 32)}
                          </p>
                        )}
                      </td>
                      <td className="px-2 py-2">
                        <p className="text-text-primary" title={parties.receiver}>
                          {clipText(parties.receiver, 48)}
                        </p>
                        {parties.receiverIsOwn && formatHouseAccountHint(displayRow) && (
                          <p className="mt-0.5 text-[10px] text-text-faint">
                            {formatHouseAccountHint(displayRow)}
                          </p>
                        )}
                        {!parties.receiverIsOwn && counterpartySide === 'receiver' && row.match_score != null && (
                          <p className="mt-0.5 text-[10px] text-text-faint">
                            {sourceLabel(row.match_source)} · Score {Math.round(Number(row.match_score) * 100)}%
                          </p>
                        )}
                        {!parties.receiverIsOwn && counterpartySide === 'receiver' && displayRow.entity_label && (
                          <p className="mt-0.5 text-[10px] text-text-faint">
                            Entität: {clipText(displayRow.entity_label, 32)}
                          </p>
                        )}
                        {!parties.receiverIsOwn && counterpartySide === 'receiver' && formatPrivateCounterpartyHint(displayRow) && (
                          <p className="mt-0.5 text-[10px] text-warning/90">
                            {formatPrivateCounterpartyHint(displayRow)}
                          </p>
                        )}
                        {!parties.receiverIsOwn && counterpartySide === 'receiver' && counterpartyHolder && (
                          <p className="mt-0.5 text-[10px] text-text-faint">
                            Kontoinhaber: {clipText(counterpartyHolder, 32)}
                          </p>
                        )}
                      </td>
                      <td className="px-2 py-2" onClick={(e) => e.stopPropagation()}>
                        <PaymentStageBankCell
                          row={displayRow}
                          busy={patchMutation.isPending || reclassifyMutation.isPending || linkCsvMutation.isPending}
                          onOpenBankReview={(id) => setBankReviewId(id)}
                        />
                      </td>
                      <td className="px-2 py-2">
                        <p className="text-text-primary leading-snug" title={row.purpose || ''}>
                          {clipText(row.purpose, 96)}
                        </p>
                        {(row.direction || row.invoice_nr_extracted) && (
                          <p className="mt-0.5 text-[10px] text-text-faint">
                            {[directionLabel(row.direction), row.invoice_nr_extracted ? `Ref: ${row.invoice_nr_extracted}` : '']
                              .filter(Boolean)
                              .join(' · ')}
                          </p>
                        )}
                      </td>
                      <td className="px-2 py-2 min-w-[300px]" onClick={(e) => e.stopPropagation()}>
                        <PaymentStageMatchingColumn
                          row={displayRow}
                          entityChoices={entityOpts}
                          contactChoices={contactOpts}
                          postingAccountOptions={postingAccountOptions}
                          tableSelectClass={MATCHING_SELECT_CLASS}
                          fieldStatus={fieldStatus}
                          selectedCandidateKey={selectedCandidateKey}
                          requestEntityLists={requestEntityLists}
                          busy={patchMutation.isPending || reclassifyMutation.isPending || linkCsvMutation.isPending}
                          onSelectCandidate={(key, cand) => setCandidateByItemId((prev) => ({ ...prev, [row.id]: { key, cand } }))}
                          onApplyCandidate={() => applyCandidate(row)}
                          onPatch={(id, payload) => patchRow(id, payload)}
                          onReclassify={(id) => reclassifyMutation.mutate(id)}
                          onOpenCreateForm={openPaymentCreateForm}
                          onApplyWorkspaceAction={handlePaymentWorkspaceAction}
                          onLinkCsv={(stageRow, csvCand) => {
                            if (!stageRow.queue_id || !csvCand?.id) return
                            linkCsvMutation.mutate({
                              referenceId: csvCand.id,
                              queueId: stageRow.queue_id,
                              stageItemId: stageRow.id,
                            })
                          }}
                        />
                      </td>
                      <td className="px-2 py-2" onClick={(e) => e.stopPropagation()}>
                        <div className="flex flex-wrap items-center gap-1">
                          <span className="rounded border border-border-glow/40 px-1.5 py-0.5 text-[10px] text-text-primary">
                            {matchingStatusLabel(row.matching_status)}
                          </span>
                          <span className={qualityBadgeClass(displayMatchQuality)}>{displayMatchQuality}</span>
                          <span className="text-[10px] text-text-muted">{matchPercent}%</span>
                        </div>
                        <p className="mt-1 text-[10px] text-text-muted">{row.processing_state}</p>
                      </td>
                      <td className="px-2 py-2">
                        <p className={`text-[10px] leading-snug ${row.commit_eligible ? 'text-success' : 'text-warning'}`}>
                          {formatOpenForCommit(row)}
                        </p>
                      </td>
                      <td className="px-2 py-2" onClick={(e) => e.stopPropagation()}>
                        {row.commit_eligible ? (
                          <button
                            type="button"
                            className="rounded border border-success/60 px-2 py-1 text-[10px] uppercase tracking-[0.16em] text-success hover:bg-success/10"
                            onClick={() => runSequentialCommit([row.id], { runIdOverride: resolveCommitRunId(row, runId) })}
                          >
                            Commit (1)
                          </button>
                        ) : (
                          <span className="text-[10px] text-text-muted" title={formatCommitBlockers(row.blocking_reasons)}>
                            blockiert
                          </span>
                        )}
                      </td>
                    </tr>
                    {expanded && (
                      <tr className="border-b border-border-glow/20 bg-bg-base/20">
                        <td colSpan={10} className="px-3 py-3 text-xs">
                          <div className="space-y-3 min-w-0">
                            <PaymentStageItemDetailPanel row={row} bundle={bundle} />
                            <PaymentClassificationWorkspace
                              row={displayRow}
                              onOpenCreateForm={(action) => openPaymentCreateForm(row, action)}
                              onApplyAction={(payload) => handlePaymentWorkspaceAction(row, payload)}
                            />
                            <div className="grid gap-3 lg:grid-cols-2">
                              <PaymentDataTakeoverPanel row={row} bundle={bundle} />
                            </div>
                          </div>
                          {row.last_error && <p className="mt-2 text-xs text-danger">Fehler: {row.last_error}</p>}
                        </td>
                      </tr>
                    )}
                  </Fragment>
                )
              })}
              {items.length === 0 && (
                <tr>
                  <td colSpan={11} className="py-6 text-center text-text-muted">
                    {runId
                      ? runStatus === 'running'
                        ? 'Run läuft — warte auf erste Stage-Zeile…'
                        : `Keine Stage-Zeilen in diesem Run (Queue pending: ${pendingCount}).`
                      : 'Tabelle leer — Queue verarbeiten starten (Live-Log wächst Buchung für Buchung).'}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </section>

      {bankReviewId && (() => {
        const reviewRow = items.find((r) => r.id === bankReviewId)
        if (!reviewRow) return null
        const bundle = bundleByItemId[reviewRow.id]
        const reviewDisplayRow = {
          ...reviewRow,
          entity_kind: resolveRowEntityKind(reviewRow) || reviewRow.entity_kind,
          entity_id: resolveRowEntityId(reviewRow) || reviewRow.entity_id,
          entity_label: resolveRowEntityLabel(reviewRow) || reviewRow.entity_label,
        }
        return (
          <PaymentBankReviewModal
            row={reviewDisplayRow}
            getEntityChoices={(kind, selectedId, selectedLabel) =>
              entityChoicesForRow(
                {
                  entity_kind: kind,
                  entity_id: selectedId,
                  entity_label: selectedLabel,
                  match_candidates: reviewRow.match_candidates,
                },
                entityLists,
                true,
              )}
            requestEntityLists={requestEntityLists}
            invoiceOptions={invoiceOptionsForRow(reviewRow, bundle)}
            busy={patchMutation.isPending}
            onClose={() => setBankReviewId(null)}
            onPatch={(id, payload) => patchMutation.mutateAsync({ itemId: id, payload })}
            onLinkBank={(bankId, extras = {}) =>
              patchMutation.mutateAsync({
                itemId: reviewRow.id,
                payload: { bank_account_id: bankId, ...extras },
              })}
          />
        )
      })()}

      {commitProgress?.open && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
          <div className="max-h-[80vh] w-full max-w-lg overflow-y-auto rounded border border-border-glow bg-bg-base p-4">
            <p className="text-sm uppercase tracking-wider">
              {commitProgress.dryRun ? 'Dry-Run' : 'Commit'}-Fortschritt ({commitProgress.done}/{commitProgress.total})
            </p>
            <ul className="mt-3 space-y-1 text-xs">
              {commitProgress.items.map((it) => (
                <li key={it.id} className={it.status === 'failed' ? 'text-danger' : it.status === 'done' ? 'text-emerald-300' : 'text-text-muted'}>
                  {it.label}: {it.status} {it.message && `— ${it.message}`}
                </li>
              ))}
            </ul>
            <button type="button" className="mt-4 rounded border border-border-glow px-3 py-1 text-xs" onClick={() => setCommitProgress(null)}>
              Schließen
            </button>
          </div>
        </div>
      )}

      <CreateEntityWhileClassifyingModal
        form={createEntityForm}
        pending={patchMutation.isPending}
        contractors={contractorsQuery.data || []}
        suppliers={suppliersQuery.data || []}
        customers={customersQuery.data || []}
        onChange={(key, value) => setCreateEntityForm((prev) => (prev ? { ...prev, values: { ...prev.values, [key]: value } } : prev))}
        onSubmit={() => { submitPaymentCreateEntityForm() }}
        onCancel={() => setCreateEntityForm(null)}
      />
    </div>
  )
}
