/** Select label for payment_posting_accounts — `{number} · {Kurz}` */
export function formatPostingAccountOption(row) {
  const number = String(row?.account_number || '').trim()
  const short = String(row?.label_short || row?.label_de || number).trim()
  const star = row?.is_top_match ? ' ★' : ''
  return {
    value: number,
    label: number ? `${number} · ${short}${star}` : short,
  }
}

export function buildPostingAccountOptions(rows = []) {
  return (rows || []).map(formatPostingAccountOption).filter((opt) => opt.value)
}
