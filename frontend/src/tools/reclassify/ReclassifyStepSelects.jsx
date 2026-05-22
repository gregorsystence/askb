import { useMemo } from 'react'
import { useQuery } from '@tanstack/react-query'
import { contractorsApi, customersApi, documentsApi, suppliersApi } from '../../lib/api'
import { supplierDisplayName } from '../../features/suppliers/supplierContactForm'

const ENTITY_OPTIONS = [
  { value: 'subunternehmer', label: 'Subunternehmer' },
  { value: 'lieferant', label: 'Lieferant' },
  { value: 'kunde', label: 'Kunde' },
  { value: 'mandant', label: 'Mandant' },
  { value: 'unknown', label: 'Unbekannt' },
]

function classificationAllowedForEntity(documentTypes, code, entityKind) {
  const dt = (documentTypes || []).find((d) => String(d.code) === String(code))
  const allowed = dt?.allowed_entity_kinds
  if (!allowed?.length) return true
  const kind = String(entityKind || '').trim()
  if (!kind || kind === 'unknown') return false
  return allowed.includes(kind)
}

export function ReclassifyStepSelects({
  documentTypeCode,
  entityKind,
  prematchEntityId,
  prematchLabel,
  onDocumentTypeChange,
  onEntityKindChange,
  onPrematchChange,
}) {
  const docTypesQuery = useQuery({
    queryKey: ['documents-types-reclassify'],
    queryFn: documentsApi.documentTypes,
  })
  const contractorsQuery = useQuery({
    queryKey: ['contractors-reclassify'],
    queryFn: contractorsApi.list,
    enabled: entityKind === 'subunternehmer',
  })
  const suppliersQuery = useQuery({
    queryKey: ['suppliers-reclassify'],
    queryFn: suppliersApi.list,
    enabled: entityKind === 'lieferant',
  })
  const customersQuery = useQuery({
    queryKey: ['customers-reclassify'],
    queryFn: customersApi.list,
    enabled: entityKind === 'kunde',
  })

  const docTypeOptions = useMemo(() => {
    return (docTypesQuery.data || []).filter((row) => {
      const storage = String(row.storage_data_table || row.storage_target_table || 'documents').toLowerCase()
      if (storage === 'documents_email') return false
      return classificationAllowedForEntity(docTypesQuery.data, row.code, entityKind)
    })
  }, [docTypesQuery.data, entityKind])

  const entityOptions = useMemo(() => {
    let options = []
    if (entityKind === 'subunternehmer') {
      options = (contractorsQuery.data || []).map((row) => ({
        value: row.id,
        label: `${row.contractor_name} ${row.contractor_first_name || ''}`.trim(),
      }))
    } else if (entityKind === 'lieferant') {
      options = (suppliersQuery.data || []).map((row) => ({
        value: row.id,
        label: supplierDisplayName(row),
      }))
    } else if (entityKind === 'kunde') {
      options = (customersQuery.data || []).map((row) => ({
        value: row.id,
        label: row.company_name,
      }))
    }
    const selectedId = String(prematchEntityId || '').trim()
    const selectedLabel = String(prematchLabel || '').trim()
    if (selectedId && selectedLabel && !options.some((opt) => String(opt.value) === selectedId)) {
      options = [{ value: selectedId, label: selectedLabel }, ...options]
    }
    return options
  }, [entityKind, contractorsQuery.data, suppliersQuery.data, customersQuery.data, prematchEntityId, prematchLabel])

  return (
    <div className="grid gap-3 md:grid-cols-3">
      <label className="flex flex-col gap-1 text-xs">
        <span className="text-text-muted">Dokumenttyp</span>
        <select className="askb-input" value={documentTypeCode || ''} onChange={(e) => onDocumentTypeChange(e.target.value)}>
          <option value="">Bitte wählen…</option>
          {docTypeOptions.map((opt) => (
            <option key={opt.code} value={opt.code}>{opt.label_de || opt.code}</option>
          ))}
        </select>
      </label>
      <label className="flex flex-col gap-1 text-xs">
        <span className="text-text-muted">Entität</span>
        <select className="askb-input" value={entityKind || ''} onChange={(e) => onEntityKindChange(e.target.value)}>
          {ENTITY_OPTIONS.map((opt) => (
            <option key={opt.value} value={opt.value}>{opt.label}</option>
          ))}
        </select>
      </label>
      <label className="flex flex-col gap-1 text-xs">
        <span className="text-text-muted">Prematch / Zuordnung</span>
        <select
          className="askb-input"
          value={prematchEntityId || ''}
          onChange={(e) => {
            const selected = entityOptions.find((opt) => opt.value === e.target.value)
            onPrematchChange(e.target.value, selected?.label || prematchLabel)
          }}
        >
          <option value="">—</option>
          {entityOptions.map((opt) => (
            <option key={opt.value} value={opt.value}>{opt.label}</option>
          ))}
        </select>
      </label>
    </div>
  )
}
