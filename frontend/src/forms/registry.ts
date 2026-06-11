import type { DocumentFormModuleLike } from './types'
import { accountFormModule } from './account_form'
import { addressFormModule } from './address_form'
import { contactFormModule } from './contact_form'
import { contractFormModule } from './contract_form'
import { entityFromMailFormModule } from './entity_from_mail_form'
import { invoiceIncomingFormModule } from './invoice_form'
import { orderFormModule } from './order_form'
import { planFormModule } from './plan_form'
import { subscheinFormModule } from './schein_form'

const REGISTRY: Record<string, DocumentFormModuleLike> = {
  invoice_incoming: invoiceIncomingFormModule,
  order_incoming: orderFormModule,
  contract: contractFormModule,
  construction_plan: planFormModule,
  subschein: subscheinFormModule,
  add_account_data: accountFormModule,
  add_address_data: addressFormModule,
  add_contact_data: contactFormModule,
  add_entity_from_mail: entityFromMailFormModule,
}

export function getFormModule(formCode: string): DocumentFormModuleLike | null {
  return REGISTRY[String(formCode || '').trim()] || null
}

export function listFormCodes(): string[] {
  return Object.keys(REGISTRY).sort()
}

/** Bridge for existing DocumentFormRenderer registry resolution. */
export function resolveFormModuleByDocType(docTypeCode: string): DocumentFormModuleLike | null {
  const code = String(docTypeCode || '').trim().toLowerCase()
  for (const mod of Object.values(REGISTRY)) {
    if (mod.docTypeCodes.some((c) => String(c).toLowerCase() === code)) {
      return mod
    }
  }
  return REGISTRY.invoice_incoming
}

export { invoiceIncomingFormModule, subscheinFormModule, accountFormModule, addressFormModule, contactFormModule, entityFromMailFormModule, planFormModule }
