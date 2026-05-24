import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { entityEmailsApi } from '../../lib/api'

export function EntityEmailsEditor({ ownerKind, ownerId }) {
  const qc = useQueryClient()
  const [email, setEmail] = useState('')
  const [label, setLabel] = useState('')

  const listQuery = useQuery({
    queryKey: ['entity-emails', ownerKind, ownerId],
    queryFn: () => entityEmailsApi.list({ owner_kind: ownerKind, owner_id: ownerId }),
    enabled: Boolean(ownerKind && ownerId),
  })

  const createMutation = useMutation({
    mutationFn: (payload) => entityEmailsApi.create(payload),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['entity-emails', ownerKind, ownerId] })
      setEmail('')
      setLabel('')
    },
  })

  if (!ownerKind || !ownerId) return null

  return (
    <div className="mt-4">
      <p className="text-[10px] uppercase tracking-[0.18em] text-text-muted">Firm-E-Mails (Matching)</p>
      <ul className="mt-2 space-y-1 text-sm">
        {(listQuery.data || []).map((row) => (
          <li key={row.id} className="text-text-primary">
            {row.email}
            {row.label ? <span className="text-text-muted"> — {row.label}</span> : null}
          </li>
        ))}
      </ul>
      <div className="mt-2 flex flex-wrap gap-2">
        <input
          className="askb-input flex-1 min-w-[12rem]"
          placeholder="E-Mail"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
        />
        <input
          className="askb-input w-32"
          placeholder="Label"
          value={label}
          onChange={(e) => setLabel(e.target.value)}
        />
        <button
          type="button"
          className="rounded border border-accent-soft/60 px-3 py-1 text-[10px] uppercase"
          disabled={!email.trim() || createMutation.isPending}
          onClick={() =>
            createMutation.mutate({
              owner_kind: ownerKind,
              owner_id: ownerId,
              email: email.trim(),
              label: label.trim() || null,
              use_for_matching: true,
            })
          }
        >
          Hinzufügen
        </button>
      </div>
    </div>
  )
}
