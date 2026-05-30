import { useMemo } from 'react'
import {
  actionLabelWhileClassifying,
  classificationActionsForRow,
} from '../../pages/email_import/adding_while_classification'

/**
 * Static Classification Workspace action bar (same as E-Mail Stage-1).
 * Doc-type extras optional via classificationType (e.g. payment → static menu only).
 */
export function ClassificationWorkspaceActions({
  classificationType = null,
  row,
  onActionClick,
  subtitle = null,
}) {
  const actions = useMemo(
    () => classificationActionsForRow(classificationType, row),
    [classificationType, row],
  )

  return (
    <div className="rounded border border-border-glow/40 bg-bg-base/20 p-3">
      <div className="flex flex-wrap items-center gap-2">
        <p className="text-[10px] uppercase tracking-[0.16em] text-text-muted shrink-0">
          Classification Workspace
        </p>
        {classificationType ? (
          <p className="text-[10px] text-text-muted shrink-0">({classificationType})</p>
        ) : null}
        <div className="flex flex-wrap gap-2">
          {actions.map((action) => (
            <button
              key={action}
              type="button"
              className="rounded border border-border-glow/60 px-2 py-1 text-[10px] uppercase tracking-[0.16em] text-text-primary hover:bg-bg-base/40"
              onClick={() => onActionClick?.(action)}
            >
              {actionLabelWhileClassifying(action)}
            </button>
          ))}
        </div>
      </div>
      {subtitle ? (
        <p className="mt-2 text-[11px] text-text-muted">{subtitle}</p>
      ) : null}
    </div>
  )
}
