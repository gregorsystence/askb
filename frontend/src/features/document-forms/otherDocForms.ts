import type { DocumentFormModule } from './types'

export const timesheetFormModule: DocumentFormModule = {
  docTypeCodes: ['subcontractor_timesheet', 'customer_timesheet'],
  fieldOrder: ['period_start', 'period_end', 'total_hours', 'worker_name', 'notes'],
  fieldDefs: {
    period_start: { key: 'period_start', label: 'Zeitraum von', type: 'date' },
    period_end: { key: 'period_end', label: 'Zeitraum bis', type: 'date' },
    total_hours: { key: 'total_hours', label: 'Stunden gesamt', type: 'text' },
    worker_name: { key: 'worker_name', label: 'Mitarbeiter / Name', type: 'text' },
    notes: { key: 'notes', label: 'Notizen', type: 'text' },
  },
}

export const orderFormModule: DocumentFormModule = {
  docTypeCodes: ['purchase_order', 'order_attachment'],
  fieldOrder: ['order_number', 'order_date', 'issuer_name', 'notes'],
  fieldDefs: {
    order_number: { key: 'order_number', label: 'Bestellnummer', type: 'text' },
    order_date: { key: 'order_date', label: 'Bestelldatum', type: 'date' },
    issuer_name: { key: 'issuer_name', label: 'Auftraggeber', type: 'text' },
    notes: { key: 'notes', label: 'Notizen', type: 'text' },
  },
}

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

export const contractFormModule: DocumentFormModule = {
  docTypeCodes: ['contract', 'contract_attachment'],
  fieldOrder: ['contract_number', 'issuer_name', 'issue_date', 'valid_until', 'notes'],
  fieldDefs: {
    contract_number: { key: 'contract_number', label: 'Vertragsnummer', type: 'text' },
    issuer_name: { key: 'issuer_name', label: 'Vertragspartner', type: 'text' },
    issue_date: { key: 'issue_date', label: 'Vertragsdatum', type: 'date' },
    valid_until: { key: 'valid_until', label: 'Gültig bis', type: 'date' },
    notes: { key: 'notes', label: 'Notizen', type: 'text' },
  },
}

export const genericDocumentFormModule: DocumentFormModule = {
  docTypeCodes: ['other', 'other_proof', 'generic'],
  fieldOrder: ['document_number', 'issuer_name', 'issue_date', 'notes'],
  fieldDefs: {
    document_number: { key: 'document_number', label: 'Dokument-Nr.', type: 'text' },
    issuer_name: { key: 'issuer_name', label: 'Aussteller', type: 'text' },
    issue_date: { key: 'issue_date', label: 'Datum', type: 'date' },
    notes: { key: 'notes', label: 'Notizen', type: 'text' },
  },
}
