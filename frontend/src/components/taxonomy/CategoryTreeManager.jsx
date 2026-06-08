import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { documentTaxonomyApi } from '../../lib/api'

const MAX_DEPTH = 3

function readError(err) {
  const detail = err?.response?.data?.detail
  if (typeof detail === 'string') return detail
  return err?.message || 'Unbekannter Fehler'
}

function CategoryRow({ node, depth, onAddChild, onRename, onDelete, busy }) {
  const [editing, setEditing] = useState(false)
  const [name, setName] = useState(node.name)
  const [childName, setChildName] = useState('')
  const [adding, setAdding] = useState(false)
  const canHaveChildren = depth < MAX_DEPTH

  return (
    <li>
      <div
        className="flex items-center gap-2 rounded px-2 py-1 hover:bg-accent-soft/10"
        style={{ paddingLeft: `${(depth - 1) * 16 + 8}px` }}
      >
        <span className="text-[10px] text-text-muted">L{node.level}</span>
        {editing ? (
          <input
            className="askb-input h-6 w-48 text-xs"
            value={name}
            autoFocus
            onChange={(e) => setName(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') {
                onRename(node.id, name)
                setEditing(false)
              } else if (e.key === 'Escape') {
                setName(node.name)
                setEditing(false)
              }
            }}
          />
        ) : (
          <span className={`text-sm ${node.is_active ? 'text-text-primary' : 'text-text-muted line-through'}`}>
            {node.name}
          </span>
        )}
        <span className="ml-auto flex items-center gap-2 text-[10px] uppercase tracking-[0.12em]">
          {canHaveChildren ? (
            <button type="button" className="text-accent-soft hover:underline" disabled={busy} onClick={() => setAdding((v) => !v)}>
              + Unter
            </button>
          ) : null}
          <button type="button" className="text-text-muted hover:underline" disabled={busy} onClick={() => setEditing((v) => !v)}>
            Umbenennen
          </button>
          <button type="button" className="text-danger hover:underline" disabled={busy} onClick={() => onDelete(node)}>
            Löschen
          </button>
        </span>
      </div>

      {adding ? (
        <div className="flex items-center gap-2 py-1" style={{ paddingLeft: `${depth * 16 + 8}px` }}>
          <input
            className="askb-input h-6 w-48 text-xs"
            value={childName}
            placeholder="Neue Unterkategorie"
            autoFocus
            onChange={(e) => setChildName(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && childName.trim()) {
                onAddChild(node.id, childName.trim())
                setChildName('')
                setAdding(false)
              } else if (e.key === 'Escape') {
                setAdding(false)
              }
            }}
          />
          <button
            type="button"
            className="rounded border border-success/60 px-2 py-0.5 text-[10px] uppercase tracking-[0.14em] text-success hover:bg-success/10 disabled:opacity-50"
            disabled={!childName.trim() || busy}
            onClick={() => {
              onAddChild(node.id, childName.trim())
              setChildName('')
              setAdding(false)
            }}
          >
            Anlegen
          </button>
        </div>
      ) : null}

      {node.children?.length ? (
        <ul>
          {node.children.map((child) => (
            <CategoryRow
              key={child.id}
              node={child}
              depth={depth + 1}
              onAddChild={onAddChild}
              onRename={onRename}
              onDelete={onDelete}
              busy={busy}
            />
          ))}
        </ul>
      ) : null}
    </li>
  )
}

/**
 * Hierarchical category management (WordPress-style): create root categories,
 * add children up to 3 levels, rename, soft-delete (only empty categories).
 * Standalone — depends only on documentTaxonomyApi.
 */
export default function CategoryTreeManager() {
  const qc = useQueryClient()
  const [rootName, setRootName] = useState('')
  const [error, setError] = useState(null)

  const { data: tree = [], isLoading } = useQuery({
    queryKey: ['document-categories'],
    queryFn: () => documentTaxonomyApi.categoryTree(),
  })

  const invalidate = () => qc.invalidateQueries({ queryKey: ['document-categories'] })

  const createMutation = useMutation({
    mutationFn: (payload) => documentTaxonomyApi.createCategory(payload),
    onSuccess: invalidate,
    onError: (err) => setError(readError(err)),
  })
  const updateMutation = useMutation({
    mutationFn: ({ id, payload }) => documentTaxonomyApi.updateCategory(id, payload),
    onSuccess: invalidate,
    onError: (err) => setError(readError(err)),
  })
  const deleteMutation = useMutation({
    mutationFn: (id) => documentTaxonomyApi.deleteCategory(id),
    onSuccess: invalidate,
    onError: (err) => setError(readError(err)),
  })

  const busy = createMutation.isPending || updateMutation.isPending || deleteMutation.isPending

  function handleAddChild(parentId, name) {
    setError(null)
    createMutation.mutate({ name, parent_id: parentId })
  }
  function handleRename(id, name) {
    setError(null)
    if (name?.trim()) updateMutation.mutate({ id, payload: { name: name.trim() } })
  }
  function handleDelete(node) {
    setError(null)
    if (node.children?.length) {
      setError('Kategorie hat Unterkategorien — zuerst diese löschen.')
      return
    }
    deleteMutation.mutate(node.id)
  }

  return (
    <div className="rounded-lg border border-border-glow/40 bg-bg-elevated/40 p-3">
      <div className="flex items-center justify-between">
        <h3 className="text-sm font-medium text-text-primary">Dokumenten-Kategorien</h3>
        <span className="text-[10px] text-text-muted">Hierarchie bis {MAX_DEPTH} Ebenen</span>
      </div>

      <div className="mt-2 flex items-center gap-2">
        <input
          className="askb-input h-7 w-56 text-xs"
          value={rootName}
          placeholder="Neue Hauptkategorie (L1)"
          onChange={(e) => setRootName(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && rootName.trim()) {
              setError(null)
              createMutation.mutate({ name: rootName.trim() })
              setRootName('')
            }
          }}
        />
        <button
          type="button"
          className="rounded border border-accent-soft/60 px-2 py-1 text-[10px] uppercase tracking-[0.14em] text-accent-soft hover:bg-accent-soft/10 disabled:opacity-50"
          disabled={!rootName.trim() || busy}
          onClick={() => {
            setError(null)
            createMutation.mutate({ name: rootName.trim() })
            setRootName('')
          }}
        >
          Hauptkategorie anlegen
        </button>
      </div>

      {error ? <p className="mt-2 text-[11px] text-danger">{error}</p> : null}

      <div className="mt-3">
        {isLoading ? (
          <p className="text-xs text-text-muted">Lade Kategorien…</p>
        ) : tree.length ? (
          <ul className="text-text-primary">
            {tree.map((node) => (
              <CategoryRow
                key={node.id}
                node={node}
                depth={1}
                onAddChild={handleAddChild}
                onRename={handleRename}
                onDelete={handleDelete}
                busy={busy}
              />
            ))}
          </ul>
        ) : (
          <p className="text-xs text-text-muted">Noch keine Kategorien angelegt.</p>
        )}
      </div>
    </div>
  )
}
