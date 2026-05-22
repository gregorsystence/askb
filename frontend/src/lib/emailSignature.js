import logoUrl from '../assets/logo_aufweiss.png'

const WEBSITE = 'www.askb.eu'

let cachedLogoDataUrl = null

function escapeHtml(value) {
  return String(value || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
}

function formatAddressLine(mandant) {
  const street = [mandant?.street, mandant?.house_number].filter(Boolean).join(' ').trim()
  const cityLine = [mandant?.postal_code, mandant?.city].filter(Boolean).join(' ').trim()
  return { street, cityLine }
}

export async function getLogoDataUrl() {
  if (cachedLogoDataUrl) return cachedLogoDataUrl
  const response = await fetch(logoUrl)
  const blob = await response.blob()
  cachedLogoDataUrl = await new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result || ''))
    reader.onerror = () => reject(reader.error)
    reader.readAsDataURL(blob)
  })
  return cachedLogoDataUrl
}

export function resolveSignatureContact(contacts, userEmail) {
  const normalizedUser = String(userEmail || '').trim().toLowerCase()
  const activeContacts = (contacts || []).filter((contact) => contact.active !== false)
  if (normalizedUser) {
    const matched = activeContacts.find((contact) => {
      const primary = String(contact.email || '').trim().toLowerCase()
      if (primary && primary === normalizedUser) return true
      return (contact.email_aliases || []).some(
        (alias) => String(alias || '').trim().toLowerCase() === normalizedUser,
      )
    })
    if (matched) return matched
  }
  return activeContacts[0] || null
}

export async function buildAskSignatureHtml({ mandant, contact }) {
  const logoDataUrl = await getLogoDataUrl()
  const { street, cityLine } = formatAddressLine(mandant)
  const addressLines = [
    street || 'Heidestraße 24a',
    cityLine || '06901 Kemberg',
  ]
  const contactLines = []
  if (contact?.phone) contactLines.push({ label: 'T:', value: contact.phone })
  if (contact?.mobile_phone) contactLines.push({ label: 'M:', value: contact.mobile_phone })
  if (contact?.email) contactLines.push({ label: 'M:', value: contact.email })
  contactLines.push({ label: 'W:', value: WEBSITE })

  const contactRows = contactLines
    .map(
      (line) => `
        <tr>
          <td style="padding:0 8px 2px 0; font-family:Arial,sans-serif; font-size:11pt; color:#111111; white-space:nowrap; vertical-align:top;">${escapeHtml(line.label)}</td>
          <td style="padding:0 0 2px 0; font-family:Arial,sans-serif; font-size:11pt; color:#111111; vertical-align:top;">${escapeHtml(line.value)}</td>
        </tr>`,
    )
    .join('')

  const addressHtml = addressLines
    .map(
      (line) => `<div style="font-family:Arial,sans-serif; font-size:11pt; color:#111111; line-height:1.35;">${escapeHtml(line)}</div>`,
    )
    .join('')

  return `
<table cellpadding="0" cellspacing="0" border="0" style="margin-top:16px;">
  <tr>
    <td style="padding:0 16px 0 0; vertical-align:top;">
      <img src="${logoDataUrl}" alt="ASKB Anlagenservice" width="180" style="display:block; border:0; outline:none; text-decoration:none;" />
    </td>
    <td style="vertical-align:top;">
      ${addressHtml}
      <table cellpadding="0" cellspacing="0" border="0" style="margin-top:8px;">
        ${contactRows}
      </table>
    </td>
  </tr>
</table>`.trim()
}

export function buildMailboxBodyHtml(bodyText, signatureHtml) {
  const paragraphs = String(bodyText || '')
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line) => `<p style="margin:0 0 8px 0; font-family:Arial,sans-serif; font-size:11pt; color:#111111;">${escapeHtml(line)}</p>`)
    .join('')
  return `${paragraphs}${signatureHtml}`
}
