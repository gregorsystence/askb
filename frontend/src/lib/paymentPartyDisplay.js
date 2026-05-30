/** Direction-aware sender/receiver labels for payment stage rows. */

function normDirection(direction) {
  const d = String(direction || '').trim().toLowerCase()
  if (d === 'incoming' || d === 'inbound') return 'inbound'
  if (d === 'outgoing' || d === 'outbound') return 'outbound'
  return ''
}

export function resolveOwnAccountLabel(row) {
  return String(
    row?.own_account_holder
    || row?.csv_reference?.own_account_label
    || '',
  ).trim()
}

export function resolveCounterpartyLabel(row) {
  return String(row?.counterparty_name || '').trim()
}

/** Counterparty bank account holder (CSV/IBAN), not the same as to_from when enriched. */
export function resolveCounterpartyAccountHolder(row) {
  const holder = String(
    row?.account_holder_name
    || row?.csv_reference?.account_holder_name
    || row?.suggested_bank_account?.account_holder_name
    || '',
  ).trim()
  const counterparty = resolveCounterpartyLabel(row)
  if (holder && holder.toLowerCase() !== counterparty.toLowerCase()) {
    return holder
  }
  return ''
}

export function resolvePaymentParties(row) {
  const counterparty = resolveCounterpartyLabel(row)
  const own = resolveOwnAccountLabel(row)
  const direction = normDirection(row?.direction)

  if (direction === 'outbound') {
    return {
      sender: own || 'Eigenes Konto',
      receiver: counterparty,
      senderIsOwn: true,
      receiverIsOwn: false,
    }
  }
  if (direction === 'inbound') {
    return {
      sender: counterparty,
      receiver: own || 'Eigenes Konto',
      senderIsOwn: false,
      receiverIsOwn: true,
    }
  }
  return {
    sender: counterparty || own || '—',
    receiver: own && own !== counterparty ? own : '—',
    senderIsOwn: !counterparty && Boolean(own),
    receiverIsOwn: Boolean(own) && own !== counterparty,
  }
}

export function paymentPartyDirectionLabel(direction) {
  const d = normDirection(direction)
  if (d === 'inbound') return 'Eingang'
  if (d === 'outbound') return 'Ausgang'
  return direction || ''
}
