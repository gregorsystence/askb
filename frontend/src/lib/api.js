import axios from 'axios'
import { tokenStore } from './tokenStore'

const baseURL = import.meta.env.VITE_API_URL || '/api/v1'

export const api = axios.create({
  baseURL,
  timeout: 15000,
})

// Plain axios for unauthenticated calls / refresh, so it won't loop.
const rawApi = axios.create({ baseURL, timeout: 15000 })

api.interceptors.request.use((config) => {
  const access = tokenStore.getAccess()
  if (access) {
    config.headers = config.headers ?? {}
    config.headers.Authorization = `Bearer ${access}`
  }
  return config
})

let refreshPromise = null
const logoutHandlers = new Set()

export function onForcedLogout(handler) {
  logoutHandlers.add(handler)
  return () => logoutHandlers.delete(handler)
}

function forceLogout() {
  tokenStore.clear()
  for (const handler of logoutHandlers) {
    try {
      handler()
    } catch (err) {
      console.error('logout handler failed', err)
    }
  }
}

async function refreshTokens() {
  const refresh = tokenStore.getRefresh()
  if (!refresh) {
    throw new Error('no refresh token')
  }
  const { data } = await rawApi.post('/auth/refresh', { refresh_token: refresh })
  tokenStore.setTokens(data.access_token, data.refresh_token)
  if (data.user) tokenStore.setUser(data.user)
  return data.access_token
}

api.interceptors.response.use(
  (resp) => resp,
  async (error) => {
    const original = error.config
    if (!original) throw error

    const status = error.response?.status
    const isRefreshCall = original.url?.includes('/auth/refresh')
    const isLoginCall = original.url?.includes('/auth/login')

    if (status === 401 && !original._retry && !isRefreshCall && !isLoginCall) {
      original._retry = true
      try {
        refreshPromise = refreshPromise || refreshTokens().finally(() => {
          refreshPromise = null
        })
        const newAccess = await refreshPromise
        original.headers = original.headers ?? {}
        original.headers.Authorization = `Bearer ${newAccess}`
        return api(original)
      } catch (refreshErr) {
        forceLogout()
        throw refreshErr
      }
    }

    throw error
  },
)

export const authApi = {
  login: (email, password) =>
    rawApi.post('/auth/login', { email, password }).then((r) => r.data),
  refresh: () => refreshTokens(),
  logout: () => {
    const refresh = tokenStore.getRefresh()
    if (!refresh) return Promise.resolve()
    return api
      .post('/auth/logout', { refresh_token: refresh })
      .catch(() => {})
  },
  me: () => api.get('/auth/me').then((r) => r.data),
}

export const contractorsApi = {
  list: () => api.get('/contractors').then((r) => r.data),
  get: (contractorId) =>
    api.get(`/contractors/${contractorId}`).then((r) => r.data),
  update: (contractorId, payload) =>
    api.put(`/contractors/${contractorId}`, payload).then((r) => r.data),
  create: (payload) =>
    api.post('/contractors', payload).then((r) => r.data),
  ocrSuggestions: (contractorId) =>
    api.get(`/contractors/${contractorId}/ocr-suggestions`).then((r) => r.data),
  applyDerived: (contractorId, payload) =>
    api.patch(`/contractors/${contractorId}`, payload).then((r) => r.data),
}

export const contractorContactsApi = {
  list: (params = {}) => api.get('/contractor-contacts', { params }).then((r) => r.data),
  create: (payload) => api.post('/contractor-contacts', payload).then((r) => r.data),
  update: (contactId, payload) =>
    api.put(`/contractor-contacts/${contactId}`, payload).then((r) => r.data),
  delete: (contactId) => api.delete(`/contractor-contacts/${contactId}`).then((r) => r.data),
}

export const documentsApi = {
  list: (params = {}) => api.get('/documents', { params }).then((r) => r.data),
  certificateStatus: () =>
    api.get('/documents/contractor-certificate-status').then((r) => r.data),
  matrix: () => api.get('/documents/matrix').then((r) => r.data),
  expiringCertificates: (params = {}) =>
    api.get('/documents/dashboard/expiring-certificates', { params }).then((r) => r.data),
  documentTypes: () => api.get('/documents/document-types').then((r) => r.data),
  listInvoices: (params = {}) => api.get('/documents/invoices', { params }).then((r) => r.data),
  invoiceConsistency: (params = {}) => api.get('/documents/invoices/consistency', { params }).then((r) => r.data),
  getInvoice: (documentId) => api.get(`/documents/${documentId}/invoice`).then((r) => r.data),
  upsertInvoice: (documentId, payload) => api.put(`/documents/${documentId}/invoice`, payload).then((r) => r.data),
  upsertInvoiceById: (invoiceId, payload) =>
    api.put(`/documents/invoices/${invoiceId}`, payload).then((r) => r.data),
  deleteInvoiceById: (invoiceId, { mode = 'db_only' } = {}) =>
    api.delete(`/documents/invoices/${invoiceId}`, { params: { mode } }).then((r) => r.data),
  pushInvoice: (documentId, payload = {}) =>
    api.post(`/documents/${documentId}/invoice/push`, payload).then((r) => r.data),
  invoiceFileBlob: (invoiceId) =>
    api
      .get(`/documents/invoices/${invoiceId}/file`, { responseType: 'blob' })
      .then((r) => ({
        blob: r.data,
        contentType: r.headers?.['content-type'] || '',
      })),
  invoiceFileUrl: (invoiceId) => {
    const access = tokenStore.getAccess()
    return `${baseURL}/documents/invoices/${invoiceId}/file?token=${encodeURIComponent(access || '')}`
  },
  fileUrl: (id) => {
    const access = tokenStore.getAccess()
    return `${baseURL}/documents/${id}/file?token=${encodeURIComponent(access || '')}`
  },
  fileBlob: (id) =>
    api
      .get(`/documents/${id}/file`, { responseType: 'blob' })
      .then((r) => ({
        blob: r.data,
        contentType: r.headers?.['content-type'] || '',
      })),
  patch: (id, payload) => api.patch(`/documents/${id}`, payload).then((r) => r.data),
  listCustomerDocuments: (params = {}) =>
    api.get('/documents-customer', { params }).then((r) => r.data),
}

export const documentsOverviewApi = {
  list: (params = {}) => api.get('/documents/overview', { params }).then((r) => r.data),
}

export const invoicesApi = {
  list: (params = {}) => api.get('/documents-invoices', { params }).then((r) => r.data),
  getById: (invoiceId) => api.get(`/documents-invoices/${invoiceId}`).then((r) => r.data),
  updateById: (invoiceId, payload) =>
    api.put(`/documents-invoices/${invoiceId}`, payload).then((r) => r.data),
  deleteById: (invoiceId, { mode = 'db_only' } = {}) =>
    api.delete(`/documents-invoices/${invoiceId}`, { params: { mode } }).then((r) => r.data),
  invoiceFileBlob: (invoiceId) =>
    api
      .get(`/documents-invoices/${invoiceId}/file`, { responseType: 'blob' })
      .then((r) => ({
        blob: r.data,
        contentType: r.headers?.['content-type'] || '',
      })),
  consistency: (params = {}) => api.get('/documents-invoices/consistency', { params }).then((r) => r.data),
  getByDocumentId: (documentId) =>
    api.get(`/documents-invoices/by-document/${documentId}`).then((r) => r.data),
  upsertByDocumentId: (documentId, payload) =>
    api.put(`/documents-invoices/by-document/${documentId}`, payload).then((r) => r.data),
  pushByDocumentId: (documentId, payload = {}) =>
    api.post(`/documents-invoices/by-document/${documentId}/push`, payload).then((r) => r.data),
  patchInvoiceCorrect: (invoiceId, payload) =>
    api.patch(`/documents-invoices/${invoiceId}/invoice-correct`, payload).then((r) => r.data),
  recomputeCorrectness: (invoiceId) =>
    api.post(`/documents-invoices/${invoiceId}/recompute-correctness`).then((r) => r.data),
  moveToWrong: (invoiceId) =>
    api.post(`/documents-invoices/${invoiceId}/move-to-wrong`).then((r) => r.data),
  listWrong: (params = {}) => api.get('/documents-invoices/wrong', { params }).then((r) => r.data),
}

export const importApi = {
  preflight: () => api.post('/documents/import-jobs/preflight', {}).then((r) => r.data),
  createJob: () => api.post('/documents/import-jobs', {}).then((r) => r.data),
  getJob: (jobId) => api.get(`/documents/import-jobs/${jobId}`).then((r) => r.data),
  advanceJob: (jobId) =>
    api.post(`/documents/import-jobs/${jobId}/advance`).then((r) => r.data),
  deleteCandidate: (batchId, candidateId) =>
    api.delete(`/documents/import-candidates/${candidateId}`, { params: { batch_id: batchId } }),
  runContractor: (jobId, queueIndex, options = {}) =>
    api
      .post(`/documents/import-jobs/${jobId}/run-contractor/${queueIndex}`, {
        skip_committed_sharepoint_files: Boolean(options.skipCommittedSharepointFiles),
      })
      .then((r) => r.data),
  pauseJob: (jobId) =>
    api.post(`/documents/import-jobs/${jobId}/pause`).then((r) => r.data),
  resumeJob: (jobId) =>
    api.post(`/documents/import-jobs/${jobId}/resume`).then((r) => r.data),
  listCandidates: (batch_id, contractor_name) =>
    api.get('/documents/import-candidates', { params: { batch_id, contractor_name } }).then((r) => r.data),
  patchCandidate: (id, payload) =>
    api.patch(`/documents/import-candidates/${id}`, payload).then((r) => r.data),
  mergeCandidates: (batch_id, candidate_ids) =>
    api
      .post('/documents/import-candidates/merge', { batch_id, candidate_ids })
      .then((r) => r.data),
  unmergeCandidates: (batch_id, page_group_id) =>
    api
      .post('/documents/import-candidates/unmerge', { batch_id, page_group_id })
      .then((r) => r.data),
  commitCandidates: (batch_id, contractor_name = null) =>
    api
      .post('/documents/import-candidates/commit', { batch_id, contractor_name })
      .then((r) => r.data),
  manualMatch: (jobId, folder_name, contractor_id) =>
    api
      .post(`/documents/import-jobs/${jobId}/manual-match`, {
        folder_name,
        contractor_id,
      })
      .then((r) => r.data),
  candidatePreviewUrl: (candidateId) => {
    const access = tokenStore.getAccess()
    return `${baseURL}/documents/import-candidates/${candidateId}/preview?token=${encodeURIComponent(
      access || '',
    )}`
  },
  migrationPreview: (params = {}) =>
    api.get('/documents/import-migration/preview', { params }).then((r) => r.data),
  migrationApply: (payload = {}) =>
    api.post('/documents/import-migration/apply', payload).then((r) => r.data),
}

export const customersApi = {
  list: (params = {}) => api.get('/customers', { params }).then((r) => r.data),
  get: (id) => api.get(`/customers/${id}`).then((r) => r.data),
  create: (payload) => api.post('/customers', payload).then((r) => r.data),
  update: (id, payload) => api.put(`/customers/${id}`, payload).then((r) => r.data),
  delete: (id) => api.delete(`/customers/${id}`).then((r) => r.data),
}

export const customerContactsApi = {
  list: (params = {}) => api.get('/customer-contacts', { params }).then((r) => r.data),
  create: (payload) => api.post('/customer-contacts', payload).then((r) => r.data),
  update: (id, payload) => api.put(`/customer-contacts/${id}`, payload).then((r) => r.data),
  delete: (id) => api.delete(`/customer-contacts/${id}`).then((r) => r.data),
}

export const mandantsApi = {
  list: (params = {}) => api.get('/mandants', { params }).then((r) => r.data),
  get: (id) => api.get(`/mandants/${id}`).then((r) => r.data),
  create: (payload) => api.post('/mandants', payload).then((r) => r.data),
  update: (id, payload) => api.put(`/mandants/${id}`, payload).then((r) => r.data),
  delete: (id) => api.delete(`/mandants/${id}`).then((r) => r.data),
}

export const mandantContactsApi = {
  list: (params = {}) => api.get('/mandant-contacts', { params }).then((r) => r.data),
  create: (payload) => api.post('/mandant-contacts', payload).then((r) => r.data),
  update: (id, payload) => api.put(`/mandant-contacts/${id}`, payload).then((r) => r.data),
  delete: (id) => api.delete(`/mandant-contacts/${id}`).then((r) => r.data),
}

export const mandantBanksApi = {
  list: (params = {}) => api.get('/mandant-banks', { params }).then((r) => r.data),
  create: (payload) => api.post('/mandant-banks', payload).then((r) => r.data),
  update: (id, payload) => api.put(`/mandant-banks/${id}`, payload).then((r) => r.data),
}

export const bankingAccountsApi = {
  list: (params = {}) => api.get('/banking-accounts', { params }).then((r) => r.data),
  create: (payload) => api.post('/banking-accounts', payload).then((r) => r.data),
  update: (id, payload) => api.put(`/banking-accounts/${id}`, payload).then((r) => r.data),
  delete: (id) => api.delete(`/banking-accounts/${id}`).then((r) => r.data),
}

export const entityEmailsApi = {
  list: (params = {}) => api.get('/entity-emails', { params }).then((r) => r.data),
  create: (payload) => api.post('/entity-emails', payload).then((r) => r.data),
  update: (id, payload) => api.put(`/entity-emails/${id}`, payload).then((r) => r.data),
  delete: (id) => api.delete(`/entity-emails/${id}`).then((r) => r.data),
}

export const buzzwordsApi = {
  list: (params = {}) => api.get('/buzzwords', { params }).then((r) => r.data),
  create: (payload) => api.post('/buzzwords', payload).then((r) => r.data),
  update: (id, payload) => api.put(`/buzzwords/${id}`, payload).then((r) => r.data),
  delete: (id) => api.delete(`/buzzwords/${id}`).then((r) => r.data),
}

export const matchingRulesApi = {
  list: () => api.get('/matching-rules').then((r) => r.data),
  create: (payload) => api.post('/matching-rules', payload).then((r) => r.data),
  update: (id, payload) => api.put(`/matching-rules/${id}`, payload).then((r) => r.data),
  learn: (payload) => api.post('/matching-rules/learn-from-correction', payload).then((r) => r.data),
}

export const suppliersApi = {
  list: (params = {}) => api.get('/suppliers', { params }).then((r) => r.data),
  create: (payload) => api.post('/suppliers', payload).then((r) => r.data),
  update: (id, payload) => api.put(`/suppliers/${id}`, payload).then((r) => r.data),
  delete: (id) => api.delete(`/suppliers/${id}`).then((r) => r.data),
}

export const supplierContactsApi = {
  list: (params = {}) => api.get('/supplier-contacts', { params }).then((r) => r.data),
  create: (payload) => api.post('/supplier-contacts', payload).then((r) => r.data),
  update: (id, payload) => api.put(`/supplier-contacts/${id}`, payload).then((r) => r.data),
  delete: (id) => api.delete(`/supplier-contacts/${id}`).then((r) => r.data),
}

export const formsApi = {
  submit: (formCode, payload) =>
    api.post(`/forms/${encodeURIComponent(formCode)}/submit`, payload).then((r) => r.data),
  validate: (formCode, payload) =>
    api.post(`/forms/${encodeURIComponent(formCode)}/validate`, payload).then((r) => r.data),
  prefill: (formCode, payload) =>
    api.post(`/forms/${encodeURIComponent(formCode)}/prefill`, payload).then((r) => r.data),
}

export const emailStageApi = {
  preflight: () => api.post('/mail-stage/preflight', {}).then((r) => r.data),
  liveReadTest: (params = {}) => api.get('/mail-stage/live-read-test', { params }).then((r) => r.data),
  scan: (payload = {}) =>
    api
      .post('/mail-stage/scan', payload, { timeout: 180000 })
      .then((r) => r.data),
  startRun: (payload = {}) =>
    api.post('/mail-stage/runs/start', payload, { timeout: 30000 }).then((r) => r.data),
  queueStats: () => api.get('/mail-stage/queue/stats').then((r) => r.data),
  activeRun: () => api.get('/mail-stage/runs/active').then((r) => r.data),
  getRun: (runId) => api.get(`/mail-stage/runs/${runId}`).then((r) => r.data),
  getRunProgress: (runId) => api.get(`/mail-stage/runs/${runId}/progress`).then((r) => r.data),
  getRunLiveLog: (runId) => api.get(`/mail-stage/runs/${runId}/live-log`).then((r) => r.data),
  pauseRun: (runId) => api.post(`/mail-stage/runs/${runId}/pause`, {}).then((r) => r.data),
  resumeRun: (runId, params = {}) =>
    api.post(`/mail-stage/runs/${runId}/resume`, {}, { params }).then((r) => r.data),
  cancelRun: (runId) => api.post(`/mail-stage/runs/${runId}/cancel`, {}).then((r) => r.data),
  cancelRunningRuns: (payload = {}) =>
    api.post('/mail-stage/runs/cancel-running', payload, { timeout: 15000 }).then((r) => r.data),
  listItems: (params = {}) => api.get('/mail-stage/items', { params }).then((r) => r.data),
  listArchive: (params = {}) => api.get('/mail-stage/archive', { params }).then((r) => r.data),
  mailboxFolders: (params = {}) => api.get('/mail-stage/mailbox/folders', { params }).then((r) => r.data),
  mailboxMessages: (params = {}) => api.get('/mail-stage/mailbox/messages', { params }).then((r) => r.data),
  mailboxMessageDetail: (emailId, params = {}) =>
    api.get(`/mail-stage/mailbox/messages/${emailId}`, { params }).then((r) => r.data),
  mailboxAttachmentFileBlob: (emailId, attachmentId) =>
    api
      .get(`/mail-stage/mailbox/messages/${emailId}/attachments/${attachmentId}/file`, {
        responseType: 'blob',
      })
      .then((r) => ({
        blob: r.data,
        contentType: r.headers?.['content-type'] || '',
      })),
  mailboxComposeUpload: (file) => {
    const form = new FormData()
    form.append('file', file)
    return api.post('/mail-stage/mailbox/compose/upload', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    }).then((r) => r.data)
  },
  mailboxSend: (payload, params = {}) =>
    api.post('/mail-stage/mailbox/send', payload, { params }).then((r) => r.data),
  mailboxReply: (emailId, payload, params = {}) =>
    api.post(`/mail-stage/mailbox/messages/${emailId}/reply`, payload, { params }).then((r) => r.data),
  mailboxThreads: (params = {}) => api.get('/mail-stage/mailbox/threads', { params }).then((r) => r.data),
  mailboxThreadDetail: (threadKey, params = {}) =>
    api.get(`/mail-stage/mailbox/threads/${encodeURIComponent(threadKey)}`, { params }).then((r) => r.data),
  patchItem: (id, payload) => api.patch(`/mail-stage/items/${id}`, payload).then((r) => r.data),
  patchAttachment: (attachmentId, payload) =>
    api.patch(`/mail-stage/attachments/${attachmentId}`, payload).then((r) => r.data),
  listAttachments: (id, params = {}) =>
    api.get(`/mail-stage/items/${id}/attachments`, { params: { lite: true, ...params }, timeout: 60000 }).then((r) => r.data),
  getClassificationBundle: (id) =>
    api.get(`/mail-stage/items/${id}/classification-bundle`, { timeout: 60000 }).then((r) => r.data),
  crossResearch: (id) => api.get(`/mail-stage/items/${id}/research`).then((r) => r.data),
  applyAction: (id, payload) => api.post(`/mail-stage/items/${id}/actions`, payload).then((r) => r.data),
  confirmItem: (id, payload = {}) => api.post(`/mail-stage/items/${id}/confirm`, payload).then((r) => r.data),
  actionEvents: (id) => api.get(`/mail-stage/items/${id}/actions/events`).then((r) => r.data),
  confirmBatch: (payload) =>
    api
      .post('/mail-stage/items/confirm-batch', payload, { timeout: 180000 })
      .then((r) => r.data),
  commitBatch: (payload) =>
    api
      .post('/mail-stage/items/commit-batch', payload, { timeout: 180000 })
      .then((r) => r.data),
  enrichAttachments: (params = {}) => api.post('/mail-stage/attachments/enrich', {}, { params }).then((r) => r.data),
  repairMissingAttachments: (payload = {}) => api.post('/mail-stage/attachments/repair-missing', payload).then((r) => r.data),
  analyzeAttachment: (attachmentId, payload = {}) =>
    api.post(`/mail-stage/attachments/${attachmentId}/analyze`, payload).then((r) => r.data),
  runReclassification: (payload = {}) =>
    api.post('/mail-stage/reclassification/run', payload).then((r) => r.data),
  resetSoft: (payload = {}) =>
    api.post('/mail-stage/reset-soft', payload).then((r) => r.data),
  tracking: () => api.get('/mail-stage/tracking').then((r) => r.data),
  cronState: () => api.get('/mail-stage/cron/state').then((r) => r.data),
  patchCronState: (payload) => api.patch('/mail-stage/cron/state', payload).then((r) => r.data),
  kpis: () => api.get('/mail-stage/kpis').then((r) => r.data),
  reconciliation: (params = {}) => api.get('/mail-stage/reconciliation', { params }).then((r) => r.data),
  attachmentFileUrl: (attachmentId) => {
    const access = tokenStore.getAccess()
    return `${baseURL}/mail-stage/attachments/${attachmentId}/file?token=${encodeURIComponent(access || '')}`
  },
  attachmentFileBlob: (attachmentId, params = {}) =>
    api
      .get(`/mail-stage/attachments/${attachmentId}/file`, { responseType: 'blob', params })
      .then((r) => ({
        blob: r.data,
        contentType: r.headers?.['content-type'] || '',
      })),
  downloadAttachmentFile: async (attachmentId, filename = 'attachment', params = {}) => {
    const { blob } = await emailStageApi.attachmentFileBlob(attachmentId, params)
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = filename
    document.body.appendChild(link)
    link.click()
    link.remove()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  },
  upsertAttachmentInvoice: (attachmentId, payload) =>
    api.put(`/mail-stage/attachments/${attachmentId}/invoice`, payload).then((r) => r.data),
  upsertAttachmentInvoiceAttachment: (attachmentId, payload) =>
    api.put(`/mail-stage/attachments/${attachmentId}/invoice-attachment`, payload).then((r) => r.data),
  spreadsheetPreview: (attachmentId) =>
    api.get(`/mail-stage/attachments/${attachmentId}/spreadsheet-preview`).then((r) => r.data),
  timesheetDomainConcept: () => api.get('/mail-stage/timesheet-domain-concept').then((r) => r.data),
}

export const buchhaltungsbutlerSyncApi = {
  preflight: () => api.get('/buchhaltungsbutler-sync/preflight').then((r) => r.data),
  listInvoices: (params = {}) =>
    api.get('/buchhaltungsbutler-sync/invoices', { params }).then((r) => r.data),
  updateBbConfig: (invoiceId, payload) =>
    api.patch(`/buchhaltungsbutler-sync/invoices/${invoiceId}/bb-config`, payload).then((r) => r.data),
  checkPresent: (invoiceId) =>
    api.post(`/buchhaltungsbutler-sync/invoices/${invoiceId}/check-present`).then((r) => r.data),
  pullStatus: (invoiceId) =>
    api.post(`/buchhaltungsbutler-sync/invoices/${invoiceId}/pull-status`).then((r) => r.data),
  validateAccount: (invoiceId) =>
    api.post(`/buchhaltungsbutler-sync/invoices/${invoiceId}/validate-account`).then((r) => r.data),
  upload: (invoiceId, payload = { dry_run: true }) =>
    api.post(`/buchhaltungsbutler-sync/invoices/${invoiceId}/upload`, payload).then((r) => r.data),
}
