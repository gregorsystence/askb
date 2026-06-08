import { invoiceIncomingFormModule } from '../../forms/invoice_form'
import { subscheinFormModule } from '../../forms/schein_form'
import { invoiceAttachmentFormModule } from './invoiceAttachmentForm'
import {
  bankStatementFormModule,
  contractFormModule,
  genericDocumentFormModule,
  orderFormModule,
  otherDocumentFormModule,
  timesheetFormModule,
} from './otherDocForms'
import type { DocumentFormModule } from './types'

const MODULES: DocumentFormModule[] = [
  invoiceIncomingFormModule,
  invoiceAttachmentFormModule,
  subscheinFormModule,
  timesheetFormModule,
  orderFormModule,
  bankStatementFormModule,
  contractFormModule,
  otherDocumentFormModule,
  genericDocumentFormModule,
]

const BY_CODE = new Map<string, DocumentFormModule>()
for (const mod of MODULES) {
  for (const code of mod.docTypeCodes) {
    BY_CODE.set(String(code).trim().toLowerCase(), mod)
  }
}

export function resolveDocumentFormModule(documentTypeCode?: string | null): DocumentFormModule {
  const code = String(documentTypeCode || '').trim().toLowerCase()
  return BY_CODE.get(code) || genericDocumentFormModule
}

export function resolveDocumentFormComponent(documentTypeCode?: string | null) {
  return resolveDocumentFormModule(documentTypeCode)
}

export {
  invoiceIncomingFormModule,
  invoiceAttachmentFormModule,
  subscheinFormModule,
  timesheetFormModule,
  orderFormModule,
  bankStatementFormModule,
  contractFormModule,
  otherDocumentFormModule,
  genericDocumentFormModule,
}
