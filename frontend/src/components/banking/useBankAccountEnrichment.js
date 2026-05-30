import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useState } from 'react'
import { bankingAccountsApi } from '../../lib/api'
import { normalizeIban } from '../../lib/ibanUtils'

const FORM_FIELDS = ['bankname', 'blz', 'iban', 'bic', 'account_holder_name']

function applyPrefillToForm(prev, prefill) {
  if (!prefill) return prev
  const next = { ...prev }
  if (prefill.iban && !next.iban) next.iban = prefill.iban
  if (prefill.blz && !next.blz) next.blz = prefill.blz
  if (prefill.bankname && !next.bankname) next.bankname = prefill.bankname
  if (prefill.bic && !next.bic) next.bic = prefill.bic
  if (prefill.account_holder_name_hint && !next.account_holder_name) {
    next.account_holder_name = prefill.account_holder_name_hint
  }
  return next
}

/**
 * Shared IBAN enrichment + banking_accounts create for all bank modals.
 */
export function useBankAccountEnrichment({
  ownerKind,
  ownerId,
  initialValues = {},
  enabled = true,
}) {
  const qc = useQueryClient()
  const [form, setForm] = useState({
    bankname: initialValues.bankname || '',
    blz: initialValues.blz || '',
    iban: initialValues.iban || '',
    bic: initialValues.bic || '',
    account_holder_name: initialValues.account_holder_name || '',
    is_active: initialValues.is_active !== false,
  })
  const [fieldSources, setFieldSources] = useState({})
  const [bicNotice, setBicNotice] = useState('')

  const ibanForCheck = normalizeIban(form.iban)

  useEffect(() => {
    setForm({
      bankname: initialValues.bankname || '',
      blz: initialValues.blz || '',
      iban: initialValues.iban || '',
      bic: initialValues.bic || '',
      account_holder_name: initialValues.account_holder_name || '',
      is_active: initialValues.is_active !== false,
    })
    setFieldSources({})
    setBicNotice('')
  }, [
    initialValues.bankname,
    initialValues.blz,
    initialValues.iban,
    initialValues.bic,
    initialValues.account_holder_name,
    initialValues.is_active,
  ])

  const prefillQuery = useQuery({
    queryKey: ['iban-prefill', ownerKind, ownerId, ibanForCheck, form.bic],
    queryFn: () => bankingAccountsApi.ibanPrefill(ibanForCheck, {
      bic: form.bic || undefined,
      account_holder_name: form.account_holder_name || undefined,
    }),
    enabled: Boolean(enabled && ibanForCheck && ibanForCheck.length >= 15),
    staleTime: 60_000,
  })

  useEffect(() => {
    if (!prefillQuery.data) return
    setForm((prev) => applyPrefillToForm(prev, prefillQuery.data))
    setFieldSources((prev) => {
      const next = { ...prev }
      for (const entry of prefillQuery.data.field_sources || []) {
        const [key, source] = String(entry).split(':')
        if (key && source && !next[key]) next[key] = source
      }
      if (prefillQuery.data.bankname && !next.bankname) next.bankname = 'openiban'
      if (prefillQuery.data.bic && !next.bic) next.bic = 'openiban'
      if (prefillQuery.data.blz && !next.blz) next.blz = 'openiban'
      return next
    })
  }, [prefillQuery.data])

  const bicLookupMutation = useMutation({
    mutationFn: (bic) => bankingAccountsApi.bicLookup(bic),
    onSuccess: (data) => {
      setForm((prev) => ({
        ...prev,
        bic: data?.bic || prev.bic,
        bankname: prev.bankname || data?.bankname || '',
        blz: prev.blz || data?.blz || '',
      }))
      setBicNotice(data?.bankname ? `Bank: ${data.bankname}` : 'BIC nicht auflösbar')
    },
    onError: () => setBicNotice('BIC-Recherche fehlgeschlagen'),
  })

  const listQuery = useQuery({
    queryKey: ['banking-accounts', ownerKind, ownerId],
    queryFn: () => bankingAccountsApi.list({ owner_kind: ownerKind, owner_id: ownerId }),
    enabled: Boolean(enabled && ownerKind && ownerId),
  })

  const createMutation = useMutation({
    mutationFn: (payload) => bankingAccountsApi.create(payload),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['banking-accounts', ownerKind] })
    },
  })

  const updateField = useCallback((key, value) => {
    const val = key === 'iban' ? normalizeIban(value) : value
    setForm((prev) => ({ ...prev, [key]: val }))
  }, [])

  const saveEnrichedAccount = useCallback(async () => {
    if (!ownerKind || !ownerId) {
      throw new Error('owner_required')
    }
    const account = await createMutation.mutateAsync({
      owner_kind: ownerKind,
      owner_id: ownerId,
      bankname: form.bankname?.trim() || null,
      blz: form.blz?.trim() || null,
      iban: normalizeIban(form.iban),
      bic: form.bic?.trim()?.toUpperCase() || null,
      account_holder_name: form.account_holder_name?.trim() || null,
      is_active: form.is_active !== false,
    })
    return account
  }, [createMutation, form, ownerId, ownerKind])

  const canSave = Boolean(form.iban?.trim() && form.account_holder_name?.trim())
  const prefillComplete = Boolean(form.iban && form.bankname && form.bic && form.account_holder_name)

  return {
    form,
    setForm,
    updateField,
    fieldSources,
    setFieldSources,
    bicNotice,
    setBicNotice,
    ibanForCheck,
    prefillQuery,
    bicLookupMutation,
    listQuery,
    createMutation,
    saveEnrichedAccount,
    canSave,
    prefillComplete,
    formFields: FORM_FIELDS,
  }
}
