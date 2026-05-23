/**
 * Übernahme-Aktionen während Stage-1-Klassifizierung.
 *
 * Zwei getrennte Quellen (kein monolithisches if/else mehr):
 * 1. Dokumenttyp → workflow-spezifische Extras (z. B. Eingangsrechnung anlegen)
 * 2. Besitzer-Typ (entity_kind) → passende Stammdaten/Kontakt-Aktionen
 */

export type ClassificationAction =
  | 'link_entity'
  | 'create_eingangsrechnung'
  | 'mark_schein_processed'
  | 'mark_mahnung'
  | 'create_subunternehmer'
  | 'create_subunternehmerkontakt'
  | 'create_lieferant'
  | 'create_lieferantenkontakt'
  | 'create_kunde'
  | 'create_kundenkontakt'
  | 'create_mandant'

export type StageRowLike = {
  entity_kind?: string | null
  prematch_entity_id?: string | null
}

const BASE_ACTIONS: ClassificationAction[] = ['link_entity']

/** Nur dokumenttyp-spezifische Workflow-Schritte — keine Stammdaten. */
const CLASSIFICATION_EXTRA_ACTIONS: Record<string, ClassificationAction[]> = {
  subcontractor_invoice: ['create_eingangsrechnung'],
  eingangsrechnung_subunternehmer: ['create_eingangsrechnung'],
  other_proof: ['mark_schein_processed'],
  scheine_subunternehmer: ['mark_schein_processed'],
  mahnungseingang: ['mark_mahnung'],
}

/** Besitzer-Typ steuert, welche Anlegen-Aktionen sinnvoll sind. */
const ENTITY_KIND_ACTIONS: Record<string, ClassificationAction[]> = {
  subunternehmer: ['create_subunternehmer', 'create_subunternehmerkontakt'],
  kunde: ['create_kunde', 'create_kundenkontakt', 'create_mandant'],
  kundenkontakt: ['create_kundenkontakt'],
  mandant: ['create_mandant'],
  lieferant: ['create_lieferant', 'create_lieferantenkontakt'],
  lieferantenkontakt: ['create_lieferantenkontakt'],
}

/** Fallback wenn Besitzer noch unbekannt — alle Anlegen-Optionen anbieten. */
const UNKNOWN_ENTITY_ACTIONS: ClassificationAction[] = [
  'create_subunternehmer',
  'create_kunde',
  'create_mandant',
  'create_lieferant',
  'create_kundenkontakt',
  'create_lieferantenkontakt',
]

const CONTACT_ACTION_BY_ENTITY: Record<string, ClassificationAction> = {
  subunternehmer: 'create_subunternehmerkontakt',
  kunde: 'create_kundenkontakt',
  lieferant: 'create_lieferantenkontakt',
}

function normalizeKey(value: string | null | undefined): string {
  return String(value || '').trim().toLowerCase()
}

function dedupeActions(actions: ClassificationAction[]): ClassificationAction[] {
  const seen = new Set<string>()
  const out: ClassificationAction[] = []
  for (const action of actions) {
    if (seen.has(action)) continue
    seen.add(action)
    out.push(action)
  }
  return out
}

export function classificationActionsForRow(
  classification: string | null | undefined,
  row: StageRowLike | null | undefined,
): ClassificationAction[] {
  const code = normalizeKey(classification)
  const entityKind = normalizeKey(row?.entity_kind)
  const hasPrematch = Boolean(String(row?.prematch_entity_id || '').trim())

  const actions: ClassificationAction[] = [...BASE_ACTIONS]

  for (const extra of CLASSIFICATION_EXTRA_ACTIONS[code] || []) {
    actions.push(extra)
  }

  if (!entityKind || entityKind === 'unknown') {
    actions.push(...UNKNOWN_ENTITY_ACTIONS)
  } else {
    actions.push(...(ENTITY_KIND_ACTIONS[entityKind] || []))
    if (hasPrematch) {
      const contactAction = CONTACT_ACTION_BY_ENTITY[entityKind]
      if (contactAction) actions.push(contactAction)
    }
  }

  return dedupeActions(actions)
}

export function actionLabelWhileClassifying(action: string): string {
  const labels: Record<string, string> = {
    link_entity: 'Entität verknüpfen',
    create_eingangsrechnung: 'Eingangsrechnung anlegen',
    mark_schein_processed: 'Schein verarbeitet',
    mark_mahnung: 'Mahnung markieren',
    create_subunternehmer: 'Subunternehmer anlegen',
    create_subunternehmerkontakt: 'Subunternehmer-Kontakt anlegen',
    create_lieferant: 'Lieferant anlegen',
    create_lieferantenkontakt: 'Lieferantenkontakt anlegen',
    create_kunde: 'Kunde anlegen',
    create_kundenkontakt: 'Kundenkontakt anlegen',
    create_mandant: 'Mandant anlegen',
  }
  return labels[action] || action
}

export function createEntityModalTitle(action: string): string {
  if (action === 'create_subunternehmer') return 'Dienstleister anlegen'
  if (action === 'create_lieferant') return 'Lieferant anlegen'
  if (action === 'create_kundenkontakt') return 'Kundenkontakt anlegen'
  if (action === 'create_lieferantenkontakt') return 'Lieferantenkontakt anlegen'
  if (action === 'create_subunternehmerkontakt') return 'Subunternehmer-Kontakt anlegen'
  if (action === 'create_kunde') return 'Kunde anlegen'
  if (action === 'create_mandant') return 'Mandant anlegen'
  return action || 'Übernahmeformular'
}

export function orderedCreateEntityFields(action: string): string[] {
  if (action === 'create_kundenkontakt') {
    return ['customer_id', 'first_name', 'last_name', 'senderemail', 'phone', 'position']
  }
  if (action === 'create_lieferantenkontakt') {
    return ['supplier_id', 'first_name', 'last_name', 'senderemail', 'phone', 'position']
  }
  if (action === 'create_subunternehmerkontakt') {
    return ['contractor_id', 'first_name', 'last_name', 'senderemail', 'phone', 'position']
  }
  return [
    'contractor_first_name',
    'contractor_name',
    'sendercompany',
    'senderstreet',
    'senderhausnr',
    'senderplz',
    'sendercity',
    'sendercountry',
    'senderemail',
    'contractor_email_alt_1',
    'contractor_email_alt_2',
  ]
}
