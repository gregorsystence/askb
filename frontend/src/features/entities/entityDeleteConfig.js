import {
  customerContactsApi,
  customersApi,
  mandantContactsApi,
  mandantsApi,
  supplierContactsApi,
  suppliersApi,
} from '../../lib/api'

/** @typedef {'supplier' | 'supplierContact' | 'customer' | 'customerContact' | 'mandant' | 'mandantContact'} EntityDeleteKind */

/** @type {Record<EntityDeleteKind, { label: string, deleteFn: (id: string) => Promise<unknown>, cascadeHint?: string }>} */
export const ENTITY_DELETE_CONFIG = {
  supplier: {
    label: 'Lieferant',
    deleteFn: (id) => suppliersApi.delete(id),
    cascadeHint: 'Alle Ansprechpartner dieses Lieferanten werden ebenfalls gelöscht.',
  },
  supplierContact: {
    label: 'Ansprechpartner',
    deleteFn: (id) => supplierContactsApi.delete(id),
  },
  customer: {
    label: 'Kunde',
    deleteFn: (id) => customersApi.delete(id),
    cascadeHint: 'Alle Kontakte dieses Kunden werden ebenfalls gelöscht.',
  },
  customerContact: {
    label: 'Kundenkontakt',
    deleteFn: (id) => customerContactsApi.delete(id),
  },
  mandant: {
    label: 'Mandant',
    deleteFn: (id) => mandantsApi.delete(id),
    cascadeHint: 'Alle Kontakte dieses Mandanten werden ebenfalls gelöscht.',
  },
  mandantContact: {
    label: 'Mandantenkontakt',
    deleteFn: (id) => mandantContactsApi.delete(id),
  },
}

export function buildDeleteDialogCopy(kind, entityLabel) {
  const config = ENTITY_DELETE_CONFIG[kind]
  const name = entityLabel || config.label
  const cascade = config.cascadeHint ? ` ${config.cascadeHint}` : ''
  return {
    title: `${config.label} löschen`,
    message: `Sind Sie sicher, dass Sie „${name}“ löschen möchten?${cascade}`,
  }
}
