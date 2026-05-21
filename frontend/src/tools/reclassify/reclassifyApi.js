import { api } from '../../lib/api'

export const reclassifyApi = {
  preview: (payload) => api.post('/reclassify/preview', payload).then((r) => r.data),
  apply: (payload) => api.post('/reclassify/apply', payload).then((r) => r.data),
  batchPreview: (payload) => api.post('/reclassify/batch/preview', payload).then((r) => r.data),
  batchApply: (payload) => api.post('/reclassify/batch/apply', payload).then((r) => r.data),
}
