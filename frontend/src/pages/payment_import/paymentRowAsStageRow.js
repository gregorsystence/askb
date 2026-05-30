/** Map payment stage row → StageRowLike for Classification Workspace prefill. */
export function paymentRowAsStageRow(row) {
  const holder = String(row?.account_holder_name || row?.counterparty_name || '').trim()
  const company = String(row?.entity_label || row?.matching_reasons?.entscheidung?.entity_label || '').trim()
  return {
    entity_kind: row?.entity_kind || null,
    prematch_entity_id: row?.entity_id || null,
    prematch_label: company || holder || null,
    sender_name: holder || company,
    sender_email: String(row?.csv_reference?.counterparty_email || '').trim() || null,
  }
}

export function paymentPrefillSuggestion(row) {
  const holder = String(row?.account_holder_name || row?.counterparty_name || '').trim()
  const parts = holder.split(/\s+/).filter(Boolean)
  const firstName = parts.length > 1 ? parts[0] : ''
  const lastName = parts.length > 1 ? parts.slice(1).join(' ') : holder
  return {
    sender_email: row?.csv_reference?.counterparty_email || null,
    first_name: firstName,
    last_name: lastName,
    sender_name: lastName || holder,
    sender_company: row?.entity_label || null,
    customer_id: row?.entity_kind === 'kunde' ? row?.entity_id : null,
    supplier_id: row?.entity_kind === 'lieferant' ? row?.entity_id : null,
    contractor_id: row?.entity_kind === 'subunternehmer' ? row?.entity_id : null,
  }
}
