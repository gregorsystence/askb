import { api, documentsApi } from './api'

export const suscheineApi = {
  list: (params = {}) => api.get('/documents/suscheine', { params }).then((r) => r.data),
  pathAudit: (params = {}) => api.get('/documents/suscheine/path-audit', { params }).then((r) => r.data),
  fileBlob: (id) => documentsApi.fileBlob(id),
}
