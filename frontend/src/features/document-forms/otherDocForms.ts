import type { DocumentFormModule } from './types'

// timesheetFormModule, orderFormModule and contractFormModule live in their own
// modules (subtype-aware / invoice-derived + dynamic rows / SU-Scheine umbrella).
export { timesheetFormModule } from './timesheetForm'
export { orderFormModule } from './orderForm'
export { contractFormModule } from './contractForm'

export const bankStatementFormModule: DocumentFormModule = {
  docTypeCodes: ['bank_statement'],
  fieldOrder: ['iban', 'statement_date', 'balance', 'notes'],
  fieldDefs: {
    iban: { key: 'iban', label: 'IBAN', type: 'text' },
    statement_date: { key: 'statement_date', label: 'Auszugsdatum', type: 'date' },
    balance: { key: 'balance', label: 'Saldo', type: 'money' },
    notes: { key: 'notes', label: 'Notizen', type: 'text' },
  },
  moneyFields: new Set(['balance']),
}

export const genericDocumentFormModule: DocumentFormModule = {
  docTypeCodes: ['other_proof', 'generic'],
  fieldOrder: ['document_number', 'issuer_name', 'issue_date', 'notes'],
  fieldDefs: {
    document_number: { key: 'document_number', label: 'Dokument-Nr.', type: 'text' },
    issuer_name: { key: 'issuer_name', label: 'Aussteller', type: 'text' },
    issue_date: { key: 'issue_date', label: 'Datum', type: 'date' },
    notes: { key: 'notes', label: 'Notizen', type: 'text' },
  },
}

// Andere Dokumente (documents_other): title/summary + standalone taxonomy
// (category tree + keyword chips). Decoupled, reusable for other doc types
// later — driven entirely by the new field types in DocumentFormRenderer.
export const otherDocumentFormModule: DocumentFormModule = {
  docTypeCodes: ['other'],
  fieldOrder: ['title', 'category_id', 'keywords', 'summary', 'document_modified_date', 'notes'],
  fieldDefs: {
    title: { key: 'title', label: 'Dokumententitel', type: 'text' },
    category_id: { key: 'category_id', label: 'Kategorie', type: 'category' },
    keywords: { key: 'keywords', label: 'Schlagwörter', type: 'keywords' },
    summary: { key: 'summary', label: 'Zusammenfassung', type: 'textarea' },
    document_modified_date: { key: 'document_modified_date', label: 'Änderungsdatum', type: 'date' },
    notes: { key: 'notes', label: 'Notizen', type: 'textarea' },
  },
}
