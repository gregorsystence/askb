import { useMemo } from 'react'
import { useQuery } from '@tanstack/react-query'
import { emailStageApi } from '../../lib/api'

/**
 * Inline classification workspace for one Stage-1 item.
 *
 * Sources its data from `/mail-stage/items/{id}/classification-bundle`
 * (see backend ClassificationBundleDTO). The workspace is purely additive:
 * the rest of the wizard page keeps its existing inline blocks and actions.
 *
 * Doc-type aware dynamic fields:
 *   - invoice / supplier_invoice / subcontractor_invoice -> invoice block
 *   - a1_certificate / *_certificate -> certificate block
 *   - default -> document block only
 *
 * The "Neu anlegen" affordances delegate back to the page via the
 * `onCreateEntity` callback so the existing inline create flow remains the
 * single Stammdaten entry point (no duplicate forms).
 */
export function ClassificationWorkspace({ itemId, classificationType, onCreateEntity }) {
  const bundleQuery = useQuery({
    queryKey: ['email-stage-classification-bundle', itemId],
    queryFn: () => emailStageApi.getClassificationBundle(itemId),
    enabled: Boolean(itemId),
    staleTime: 4000,
  })

  const bundle = bundleQuery.data
  const email = bundle?.email
  const documents = bundle?.documents || []
  const invoices = bundle?.invoices || []
  const certificates = bundle?.certificates || []
  const blockingReasons = useMemo(() => {
    const seen = new Set()
    for (const doc of documents) {
      for (const r of (doc.blocking_reasons || [])) seen.add(r)
    }
    return Array.from(seen)
  }, [documents])
  const requiredMissing = useMemo(() => {
    const seen = new Set()
    for (const doc of documents) {
      for (const r of (doc.required_missing || [])) seen.add(r)
    }
    return Array.from(seen)
  }, [documents])

  if (bundleQuery.isLoading) {
    return (
      <div className="mt-3 rounded border border-border-glow/30 bg-bg-base/10 p-2">
        <p className="text-[10px] uppercase tracking-[0.16em] text-text-muted">
          Classification Workspace
        </p>
        <p className="text-text-muted text-xs">Lade Klassifizierungsdaten...</p>
      </div>
    )
  }

  if (bundleQuery.isError || !bundle) {
    return null
  }

  const looksLikeInvoice = invoices.length > 0
    || /invoice|rechnung|faktura/i.test(String(classificationType || ''))
  const looksLikeCertificate = certificates.length > 0
    || /certificate|nachweis|schein|pass|a1/i.test(String(classificationType || ''))

  return (
    <div className="mt-3 rounded border border-border-glow/40 bg-bg-base/20 p-3">
      <div className="flex items-center justify-between">
        <p className="text-[10px] uppercase tracking-[0.16em] text-text-muted">
          Classification Workspace
        </p>
        <p className="text-[10px] text-text-muted">
          Doc-Type: {email?.classification_type || classificationType || '—'}
        </p>
      </div>

      {blockingReasons.length > 0 && (
        <div className="mt-2 rounded border border-danger/40 bg-danger/10 px-3 py-2 text-xs text-danger">
          <p className="font-medium">Blocker</p>
          <ul className="ml-4 list-disc">
            {blockingReasons.map((r) => (
              <li key={r}>{r}</li>
            ))}
          </ul>
        </div>
      )}

      {requiredMissing.length > 0 && (
        <div className="mt-2 rounded border border-warning/40 bg-warning/10 px-3 py-2 text-xs text-warning">
          <p className="font-medium">Pflichtfelder fehlen</p>
          <ul className="ml-4 list-disc">
            {requiredMissing.map((r) => (
              <li key={r}>{r}</li>
            ))}
          </ul>
        </div>
      )}

      {documents.length > 0 && (
        <div className="mt-3 grid grid-cols-1 gap-2 text-xs lg:grid-cols-2">
          {documents.map((doc) => (
            <div
              key={doc.attachment_id}
              className="rounded border border-border-glow/30 bg-bg-base/10 p-2"
            >
              <p className="text-[10px] uppercase tracking-[0.16em] text-text-muted">
                Dokument: {doc.attachment_name || doc.attachment_id}
              </p>
              <p className="text-text-primary">
                Typ: {doc.doc_type_code}{doc.doc_type_label_de ? ` (${doc.doc_type_label_de})` : ''}
              </p>
              <p className="text-text-muted">
                OCR: {doc.ocr_status} {doc.text_is_empty ? '· kein Text' : ''}
              </p>
              {doc.llm_used && (
                <p className="text-text-muted">
                  LLM-Fallback genutzt {doc.llm_revalidated ? '· revalidiert' : '· offen'}
                </p>
              )}
              {Object.keys(doc.accepted_fields || {}).length > 0 && (
                <details className="mt-1">
                  <summary className="cursor-pointer text-[10px] uppercase tracking-[0.16em] text-text-muted">
                    Felder ({Object.keys(doc.accepted_fields).length})
                  </summary>
                  <pre className="mt-1 overflow-x-auto whitespace-pre-wrap text-[10px] text-text-primary">
                    {JSON.stringify(doc.accepted_fields, null, 2)}
                  </pre>
                </details>
              )}
            </div>
          ))}
        </div>
      )}

      {looksLikeInvoice && (
        <div className="mt-3 rounded border border-accent/40 bg-accent/5 p-2 text-xs">
          <p className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Rechnungsdaten</p>
          {invoices.length === 0 && (
            <p className="text-text-muted">Noch keine Rechnungs-Extraktion verfügbar.</p>
          )}
          {invoices.map((inv) => (
            <div key={inv.attachment_id} className="grid grid-cols-2 gap-x-3 gap-y-1">
              <p>Rechnungsnr.: <span className="text-text-primary">{inv.invoice_nr || '—'}</span></p>
              <p>Rechnungsdatum: <span className="text-text-primary">{inv.invoice_date || '—'}</span>
                {inv.invoice_date_source ? ` (${inv.invoice_date_source})` : ''}
                {inv.invoice_date_ambiguous ? ' · mehrdeutig' : ''}
              </p>
              <p>Netto: <span className="text-text-primary">{inv.value_net_euro ?? '—'}</span></p>
              <p>MwSt: <span className="text-text-primary">{inv.value_vat_euro ?? '—'}</span></p>
              <p>Brutto: <span className="text-text-primary">{inv.value_gross_euro ?? '—'}</span></p>
              <p>Lieferant: <span className="text-text-primary">{inv.sender_company || '—'}</span></p>
            </div>
          ))}
        </div>
      )}

      {looksLikeCertificate && (
        <div className="mt-3 rounded border border-accent/40 bg-accent/5 p-2 text-xs">
          <p className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Schein / Zertifikat</p>
          {certificates.length === 0 && (
            <p className="text-text-muted">Noch keine Zertifikats-Extraktion verfügbar.</p>
          )}
          {certificates.map((cert) => (
            <div key={cert.attachment_id} className="grid grid-cols-2 gap-x-3 gap-y-1">
              <p>Typ: <span className="text-text-primary">{cert.cert_type || '—'}</span></p>
              <p>Referenznr.: <span className="text-text-primary">{cert.cert_reference_no || '—'}</span></p>
              <p>Gültig ab: <span className="text-text-primary">{cert.valid_from || '—'}</span></p>
              <p>Gültig bis: <span className="text-text-primary">{cert.valid_until || '—'}</span></p>
              {cert.is_replacement_of_existing && (
                <p className="col-span-2 text-warning">
                  Ersetzt bestehendes Dokument {cert.replaced_document_id || ''}
                </p>
              )}
            </div>
          ))}
        </div>
      )}

      {typeof onCreateEntity === 'function' && (
        <div className="mt-3 flex flex-wrap gap-2">
          <button
            type="button"
            className="rounded border border-accent/60 px-2 py-1 text-[10px] uppercase tracking-[0.16em] text-accent hover:bg-accent/10"
            onClick={() => onCreateEntity({ kind: 'subunternehmer' })}
          >
            Subunternehmer neu anlegen
          </button>
          <button
            type="button"
            className="rounded border border-accent/60 px-2 py-1 text-[10px] uppercase tracking-[0.16em] text-accent hover:bg-accent/10"
            onClick={() => onCreateEntity({ kind: 'lieferant' })}
          >
            Lieferant neu anlegen
          </button>
        </div>
      )}
    </div>
  )
}
