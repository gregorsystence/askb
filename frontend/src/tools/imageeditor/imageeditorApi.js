import { api } from '../../lib/api'

export const imageeditorApi = {
  listScheinThumbnails: (contractorId) =>
    api.get(`/tools/imageeditor/contractors/${contractorId}/schein-thumbnails`).then((r) => r.data),
  uploadPortrait: (contractorId, file) => {
    const form = new FormData()
    form.append('file', file)
    return api.post(`/tools/imageeditor/contractors/${contractorId}/portrait`, form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    }).then((r) => r.data)
  },
  portraitFromSchein: (contractorId, documentId) =>
    api.post(`/tools/imageeditor/contractors/${contractorId}/portrait/from-schein/${documentId}`).then((r) => r.data),
  portraitUrl: (contractorId) => `/api/v1/tools/imageeditor/contractors/${contractorId}/portrait`,
  // The portrait GET requires the Bearer token; load it as an authenticated blob and
  // return an object URL so it can be used as an <img src> without a 401.
  portraitBlobUrl: (contractorId, params = {}) =>
    api
      .get(`/tools/imageeditor/contractors/${contractorId}/portrait`, { responseType: 'blob', params })
      .then((r) => URL.createObjectURL(r.data)),
}

export async function openCropPortrait(props) {
  const { default: openModal } = await import('./openCropPortrait.jsx')
  return openModal(props)
}
