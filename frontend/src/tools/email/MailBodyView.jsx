function wrapHtmlForIframe(html) {
  const raw = String(html || '').trim()
  if (!raw) return ''
  if (/^\s*<html[\s>]/i.test(raw)) return raw
  return `<!doctype html>
<html lang="de">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <base target="_blank" rel="noopener noreferrer" />
  <style>
    html, body { margin: 0; padding: 0; background: #ffffff; color: #111111; }
    body {
      padding: 12px 14px;
      font-family: "Segoe UI", Arial, sans-serif;
      font-size: 14px;
      line-height: 1.5;
      word-wrap: break-word;
      overflow-wrap: anywhere;
    }
    img { max-width: 100%; height: auto; }
    table { max-width: 100%; }
    a { color: #1d4ed8; }
  </style>
</head>
<body>${raw}</body>
</html>`
}

/** Plain fallback: one source only — no preview/signature stacking on full body_text. */
export function mailPlainBodyText({ body_text: bodyText, body_preview: bodyPreview, signature_text: signatureText }) {
  const full = String(bodyText || '').trim()
  if (full) return full
  const preview = String(bodyPreview || '').trim()
  const signature = String(signatureText || '').trim()
  if (preview && signature && !preview.includes(signature) && !signature.includes(preview)) {
    return `${preview}\n\n${signature}`
  }
  return preview || signature || ''
}

export function MailBodyView({
  body_html: bodyHtml,
  body_text: bodyText,
  body_preview: bodyPreview,
  signature_text: signatureText,
  className = '',
  plainClassName = '',
  iframeMinHeight = 160,
  iframeMaxHeight = 320,
}) {
  const html = String(bodyHtml || '').trim()
  if (html) {
    return (
      <iframe
        title="E-Mail-Inhalt"
        sandbox=""
        srcDoc={wrapHtmlForIframe(html)}
        className={`w-full rounded border border-border-glow/30 bg-white ${className}`}
        style={{ minHeight: iframeMinHeight, maxHeight: iframeMaxHeight, background: '#ffffff' }}
      />
    )
  }

  const plain = mailPlainBodyText({ body_text: bodyText, body_preview: bodyPreview, signature_text: signatureText })
  return (
    <pre className={`whitespace-pre-wrap break-words font-sans text-text-primary ${plainClassName}`}>
      {plain || '—'}
    </pre>
  )
}
