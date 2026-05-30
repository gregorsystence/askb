import { useMemo } from 'react'
import { ClassificationWorkspaceActions } from '../../components/classification/ClassificationWorkspaceActions'
import { paymentRowAsStageRow } from './paymentRowAsStageRow'

/**
 * Payments Stage-1 workspace — same static action menu as E-Mail importer,
 * prefilled from counterparty / account holder / prematch fields.
 */
export function PaymentClassificationWorkspace({
  row,
  onOpenCreateForm,
  onApplyAction,
}) {
  const stageRow = useMemo(() => paymentRowAsStageRow(row), [row])

  function handleAction(action) {
    if (action.startsWith('create_') && typeof onOpenCreateForm === 'function') {
      onOpenCreateForm(action)
      return
    }
    if (typeof onApplyAction !== 'function') return
    onApplyAction({
      action_type: action,
      payload: {
        entity_id: row?.entity_id,
        entity_kind: row?.entity_kind,
        label: row?.entity_label || stageRow.prematch_label,
      },
    })
  }

  return (
    <ClassificationWorkspaceActions
      classificationType="payment"
      row={stageRow}
      onActionClick={handleAction}
      subtitle="Zahlung klassifiziert — Entität/Kontakt über Prematch oder Anlegen verknüpfen."
    />
  )
}
