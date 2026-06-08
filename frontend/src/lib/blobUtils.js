/**
 * Re-wraps a Blob as `application/pdf` when the filename or existing content-type
 * indicates it is a PDF. Ensures mobile browsers (especially iOS Safari) render the
 * document inline rather than triggering a download or rendering a blank page.
 *
 * @param {Blob} blob - Blob returned by an axios responseType:'blob' request
 * @param {{ filename?: string, contentType?: string }} opts
 * @returns {Blob}
 */
export function ensurePdfBlob(blob, { filename = '', contentType = '' } = {}) {
  const type = String(blob?.type || contentType || '').toLowerCase()
  const name = String(filename || '').toLowerCase()
  const isPdf =
    type === 'application/pdf' ||
    ((type === '' || type === 'application/octet-stream') && name.endsWith('.pdf'))
  if (isPdf && type !== 'application/pdf') {
    return new Blob([blob], { type: 'application/pdf' })
  }
  return blob
}
