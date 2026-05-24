import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { buzzwordsApi, matchingRulesApi } from '../lib/api'

const DEP_GRAPH = [
  'document_types',
  'document_value_buzzwords',
  'matching_rules',
  'email_bool (legacy + shadow)',
  'evaluate_for_doctype',
  'commit_for_doctype',
]

export function SettingsHeuristicsPage() {
  const qc = useQueryClient()
  const [tab, setTab] = useState('buzzwords')
  const [editBuzzwordId, setEditBuzzwordId] = useState(null)
  const [editRuleId, setEditRuleId] = useState(null)
  const [buzzwordDraft, setBuzzwordDraft] = useState({ field_key: '', pattern: '', priority: 100, is_active: true })
  const [ruleDraft, setRuleDraft] = useState({
    rule_type: 'classification',
    priority: 100,
    is_active: true,
    conditions: '{}',
    actions: '{}',
  })

  const buzzwordsQuery = useQuery({ queryKey: ['buzzwords'], queryFn: () => buzzwordsApi.list() })
  const rulesQuery = useQuery({ queryKey: ['matching-rules'], queryFn: () => matchingRulesApi.list() })

  const saveBuzzword = useMutation({
    mutationFn: (payload) =>
      editBuzzwordId ? buzzwordsApi.update(editBuzzwordId, payload) : buzzwordsApi.create(payload),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['buzzwords'] })
      setEditBuzzwordId(null)
      setBuzzwordDraft({ field_key: '', pattern: '', priority: 100, is_active: true })
    },
  })

  const saveRule = useMutation({
    mutationFn: (payload) =>
      editRuleId ? matchingRulesApi.update(editRuleId, payload) : matchingRulesApi.create(payload),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['matching-rules'] })
      setEditRuleId(null)
      setRuleDraft({ rule_type: 'classification', priority: 100, is_active: true, conditions: '{}', actions: '{}' })
    },
  })

  function parseJsonField(raw, fallback) {
    try {
      return JSON.parse(raw || '{}')
    } catch {
      return fallback
    }
  }

  return (
    <div className="p-6">
      <h1 className="text-lg font-semibold text-text-primary">Heuristik</h1>
      <p className="mt-1 text-sm text-text-muted">Buzzwords und Matching-Regeln (DB-driven).</p>

      <div className="mt-4 flex gap-2">
        <button
          type="button"
          className={`rounded px-3 py-1 text-xs uppercase ${tab === 'buzzwords' ? 'bg-accent/20' : 'border border-border-glow/40'}`}
          onClick={() => setTab('buzzwords')}
        >
          Buzzwords
        </button>
        <button
          type="button"
          className={`rounded px-3 py-1 text-xs uppercase ${tab === 'rules' ? 'bg-accent/20' : 'border border-border-glow/40'}`}
          onClick={() => setTab('rules')}
        >
          Regeln
        </button>
        <button
          type="button"
          className={`rounded px-3 py-1 text-xs uppercase ${tab === 'graph' ? 'bg-accent/20' : 'border border-border-glow/40'}`}
          onClick={() => setTab('graph')}
        >
          Abhängigkeiten
        </button>
      </div>

      {tab === 'buzzwords' ? (
        <div className="mt-4 space-y-3">
          <div className="grid gap-2 sm:grid-cols-4">
            <input
              className="rounded border border-border-glow/40 bg-bg-base px-2 py-1 text-sm"
              placeholder="field_key"
              value={buzzwordDraft.field_key}
              onChange={(e) => setBuzzwordDraft({ ...buzzwordDraft, field_key: e.target.value })}
            />
            <input
              className="rounded border border-border-glow/40 bg-bg-base px-2 py-1 text-sm sm:col-span-2"
              placeholder="pattern"
              value={buzzwordDraft.pattern}
              onChange={(e) => setBuzzwordDraft({ ...buzzwordDraft, pattern: e.target.value })}
            />
            <button
              type="button"
              className="rounded border border-accent-soft/60 px-3 py-1 text-xs uppercase"
              onClick={() => saveBuzzword.mutate(buzzwordDraft)}
            >
              {editBuzzwordId ? 'Speichern' : 'Anlegen'}
            </button>
          </div>
          <ul className="divide-y divide-border-glow/30 rounded border border-border-glow/40">
            {(buzzwordsQuery.data || []).map((row) => (
              <li
                key={row.id}
                className="flex cursor-pointer items-center justify-between gap-3 px-3 py-2 text-sm hover:bg-bg-elev/40"
                onClick={() => {
                  setEditBuzzwordId(row.id)
                  setBuzzwordDraft({
                    field_key: row.field_key,
                    pattern: row.pattern,
                    priority: row.priority,
                    is_active: row.is_active,
                  })
                }}
              >
                <span className="font-mono text-xs text-text-muted">{row.field_key}</span>
                <span className="truncate text-text-primary">{row.pattern}</span>
                <span className="text-text-muted">{row.priority}</span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {tab === 'rules' ? (
        <div className="mt-4 space-y-3">
          <div className="grid gap-2">
            <div className="grid gap-2 sm:grid-cols-3">
              <input
                className="rounded border border-border-glow/40 bg-bg-base px-2 py-1 text-sm"
                placeholder="rule_type"
                value={ruleDraft.rule_type}
                onChange={(e) => setRuleDraft({ ...ruleDraft, rule_type: e.target.value })}
              />
              <input
                type="number"
                className="rounded border border-border-glow/40 bg-bg-base px-2 py-1 text-sm"
                placeholder="priority"
                value={ruleDraft.priority}
                onChange={(e) => setRuleDraft({ ...ruleDraft, priority: Number(e.target.value) })}
              />
              <button
                type="button"
                className="rounded border border-accent-soft/60 px-3 py-1 text-xs uppercase"
                onClick={() =>
                  saveRule.mutate({
                    rule_type: ruleDraft.rule_type,
                    priority: ruleDraft.priority,
                    is_active: ruleDraft.is_active,
                    conditions: parseJsonField(ruleDraft.conditions, {}),
                    actions: parseJsonField(ruleDraft.actions, {}),
                  })
                }
              >
                {editRuleId ? 'Regel speichern' : 'Regel anlegen'}
              </button>
            </div>
            <textarea
              className="min-h-[80px] rounded border border-border-glow/40 bg-bg-base px-2 py-1 font-mono text-xs"
              placeholder="conditions JSON"
              value={ruleDraft.conditions}
              onChange={(e) => setRuleDraft({ ...ruleDraft, conditions: e.target.value })}
            />
            <textarea
              className="min-h-[60px] rounded border border-border-glow/40 bg-bg-base px-2 py-1 font-mono text-xs"
              placeholder="actions JSON"
              value={ruleDraft.actions}
              onChange={(e) => setRuleDraft({ ...ruleDraft, actions: e.target.value })}
            />
          </div>
          <ul className="divide-y divide-border-glow/30 rounded border border-border-glow/40">
            {(rulesQuery.data || []).map((row) => (
              <li
                key={row.id}
                className="cursor-pointer px-3 py-2 text-sm hover:bg-bg-elev/40"
                onClick={() => {
                  setEditRuleId(row.id)
                  setRuleDraft({
                    rule_type: row.rule_type || 'classification',
                    priority: row.priority ?? 100,
                    is_active: row.is_active !== false,
                    conditions: JSON.stringify(row.conditions || {}, null, 2),
                    actions: JSON.stringify(row.actions || {}, null, 2),
                  })
                }}
              >
                <span className="font-mono text-xs text-text-muted">p{row.priority}</span>{' '}
                <span className="text-text-primary">{row.rule_type}</span>{' '}
                <span className="text-text-muted">{JSON.stringify(row.conditions)}</span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {tab === 'graph' ? (
        <div className="mt-4 rounded border border-border-glow/40 bg-bg-elev/30 p-4">
          <p className="text-xs uppercase tracking-[0.18em] text-text-muted">Abhängigkeits-Graph (read-only)</p>
          <ol className="mt-3 list-decimal space-y-1 pl-5 text-sm text-text-primary">
            {DEP_GRAPH.map((node) => (
              <li key={node}>{node}</li>
            ))}
          </ol>
          <p className="mt-3 text-xs text-text-muted">
            Legacy-Kette bleibt authoritative bis HM-Checkpoint (BLOCK H). rule_engine läuft shadow-only.
          </p>
        </div>
      ) : null}
    </div>
  )
}
