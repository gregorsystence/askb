import { formatMoneyDE } from '../../lib/currencyFormat'

export function InvoicePreviewBlock({ bundle, classificationType }) {
  const invoices = bundle?.invoices || []
  const looksLikeInvoice =
    invoices.length > 0 || /invoice|rechnung|faktura|korrektur|gutschrift/i.test(String(classificationType || ''))

  if (!looksLikeInvoice) {
    return null
  }

  return (
    <div className="mt-3 rounded border border-accent/40 bg-accent/5 p-2 text-xs">
      <p className="text-[10px] uppercase tracking-[0.16em] text-text-muted">Rechnungsdaten</p>
      {invoices.length === 0 && (
        <p className="text-text-muted">Noch keine Rechnungs-Extraktion verfügbar.</p>
      )}
      {invoices.map((inv) => {
        const currency = String(inv.currency || 'EUR').toUpperCase()
        const formatAmount = (raw) => (raw != null && raw !== '' ? formatMoneyDE(raw, currency) : '—')
        return (
          <div key={inv.attachment_id} className="mt-2 grid grid-cols-1 gap-x-3 gap-y-1">
            {inv.is_correction && (
              <p className="col-span-2 text-warning">Korrektur-Rechnung / Gutschrift</p>
            )}
            <p>Rechnungsnr.: <span className="text-text-primary">{inv.invoice_nr || '—'}</span></p>
            <p>
              Rechnungsdatum: <span className="text-text-primary">{inv.invoice_date || '—'}</span>
              {inv.invoice_date_source ? ` (${inv.invoice_date_source})` : ''}
              {inv.invoice_date_ambiguous ? ' · mehrdeutig' : ''}
            </p>
            <p>Währung: <span className="text-text-primary">{currency}</span></p>
            <p>Netto: <span className="text-text-primary">{formatAmount(inv.value_net_euro)}</span></p>
            <p>USt %: <span className="text-text-primary">{inv.value_vat_percent != null && inv.value_vat_percent !== '' ? String(inv.value_vat_percent).replace(/[€zł\s]/g, '') : '—'}</span></p>
            <p>MwSt: <span className="text-text-primary">{formatAmount(inv.value_vat_euro)}</span></p>
            <p>
              Brutto:{' '}
              <span className="text-text-primary">
                {formatAmount(inv.value_gross_euro ?? inv.value_euro)}
              </span>
            </p>
            <p>Lieferant: <span className="text-text-primary">{inv.sender_company || '—'}</span></p>
          </div>
        )
      })}
    </div>
  )
}
