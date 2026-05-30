import { useMemo } from 'react'
import { useQuery } from '@tanstack/react-query'
import { bankingAccountsApi } from '../../lib/api'

const NAME_STOP_WORDS = new Set(['gmbh', 'ug', 'ag', 'kg', 'ohg', 'stb', 'steuerberater', 'montagedienst', 'mtb'])

function normalizeName(value) {
  return String(value || '').toLowerCase().replace(/[^a-zäöüß0-9]+/g, ' ').trim()
}

function significantNameTokens(value) {
  return normalizeName(value).split(/\s+/).filter((t) => t.length > 2 && !NAME_STOP_WORDS.has(t))
}

/** True when account holder plausibly belongs to the entity label (filters wrong owner_id links). */
export function holderMatchesEntityLabel(holder, entityLabel) {
  const holderTokens = significantNameTokens(holder)
  const entityTokens = significantNameTokens(entityLabel)
  if (!holderTokens.length || !entityTokens.length) return true
  const overlap = holderTokens.filter((t) =>
    entityTokens.some((u) => u === t || u.includes(t) || t.includes(u)),
  )
  return overlap.length >= 2 || overlap.some((t) => t.length >= 5)
}

export function useBanksByOwner(ownerKind, { enabled = true } = {}) {
  const query = useQuery({
    queryKey: ['banking-accounts', ownerKind, 'all'],
    queryFn: () => bankingAccountsApi.list({ owner_kind: ownerKind }),
    enabled: Boolean(ownerKind && enabled),
    staleTime: 60_000,
    refetchOnMount: 'always',
  })

  const byOwnerId = useMemo(() => {
    const map = new Map()
    for (const bank of query.data || []) {
      const key = String(bank.owner_id)
      if (!map.has(key)) map.set(key, [])
      map.get(key).push(bank)
    }
    for (const list of map.values()) {
      list.sort((a, b) => Number(Boolean(b.is_active)) - Number(Boolean(a.is_active)))
    }
    return map
  }, [query.data])

  return { ...query, byOwnerId, allBanks: query.data || [] }
}

export function banksForOwner(byOwnerId, allBanks, ownerId, entityLabel, ownerNames = {}) {
  const ownerPersonLabel = [ownerNames.ownerFirstName, ownerNames.ownerLastName]
    .filter(Boolean)
    .join(' ')
    .trim()
  const holderLabels = [entityLabel, ownerPersonLabel].filter(Boolean)

  function matchesHolder(holder) {
    if (!holderLabels.length) return true
    return holderLabels.some((label) => holderMatchesEntityLabel(holder, label))
  }

  const direct = byOwnerId.get(String(ownerId)) || []
  if (direct.length) {
    const filtered = direct.filter((bank) => matchesHolder(bank.account_holder_name))
    // owner_id is SoT — do not hide all linked accounts when holder is the Inhaber (Einzelunternehmer)
    return filtered.length ? filtered : direct
  }

  const fallback = (allBanks || []).filter((bank) => matchesHolder(bank.account_holder_name))
  fallback.sort((a, b) => Number(Boolean(b.is_active)) - Number(Boolean(a.is_active)))
  return fallback
}

export function primaryBankForOwner(byOwnerId, ownerId, entityLabel, allBanks = [], ownerNames = {}) {
  const list = banksForOwner(byOwnerId, allBanks, ownerId, entityLabel, ownerNames)
  return list.find((bank) => bank.is_active) || list[0] || null
}
