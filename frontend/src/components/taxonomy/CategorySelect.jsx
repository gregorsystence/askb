import { useMemo } from 'react'
import { useQuery } from '@tanstack/react-query'

import { documentTaxonomyApi } from '../../lib/api'

function flatten(nodes, depth = 0, acc = []) {
  for (const node of nodes || []) {
    acc.push({ id: node.id, name: node.name, depth, path: node.path })
    if (node.children?.length) flatten(node.children, depth + 1, acc)
  }
  return acc
}

/**
 * Category picker built from the hierarchical taxonomy tree, rendered as an
 * indented dropdown. Controlled via `value` (category_id) + `onChange`.
 * Standalone — depends only on documentTaxonomyApi.
 */
export default function CategorySelect({ value = '', onChange, disabled = false }) {
  const { data: tree = [], isLoading } = useQuery({
    queryKey: ['document-categories'],
    queryFn: () => documentTaxonomyApi.categoryTree(),
    staleTime: 30_000,
  })

  const flat = useMemo(() => flatten(tree), [tree])

  return (
    <select
      className="askb-input"
      disabled={disabled || isLoading}
      value={String(value ?? '')}
      onChange={(e) => onChange?.(e.target.value)}
    >
      <option value="">— Keine Kategorie —</option>
      {flat.map((opt) => (
        <option key={opt.id} value={opt.id}>
          {`${'\u00A0\u00A0'.repeat(opt.depth)}${opt.depth ? '└ ' : ''}${opt.name}`}
        </option>
      ))}
    </select>
  )
}
