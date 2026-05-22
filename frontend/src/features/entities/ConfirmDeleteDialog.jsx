/**
 * Reusable delete confirmation dialog for entity master data (Lieferant, Kunde, Mandant, …).
 */
export function ConfirmDeleteDialog({
  open,
  title = 'Eintrag löschen',
  message = 'Sind Sie sicher, dass Sie diesen Eintrag löschen möchten?',
  confirmLabel = 'Löschen',
  cancelLabel = 'Abbrechen',
  pending = false,
  onConfirm,
  onCancel,
}) {
  if (!open) return null

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4"
      role="presentation"
      onClick={pending ? undefined : onCancel}
    >
      <div
        className="w-full max-w-md rounded border border-border-glow/60 bg-bg-base p-5 shadow-lg"
        role="dialog"
        aria-modal="true"
        aria-labelledby="confirm-delete-title"
        onClick={(event) => event.stopPropagation()}
      >
        <p id="confirm-delete-title" className="text-sm font-medium text-text-primary">
          {title}
        </p>
        <p className="mt-2 text-sm text-text-muted">{message}</p>
        <div className="mt-4 flex flex-wrap justify-end gap-2">
          <button
            type="button"
            className="rounded border border-border-glow/60 px-4 py-2 text-xs uppercase tracking-[0.16em] text-text-muted hover:text-text-primary"
            disabled={pending}
            onClick={onCancel}
          >
            {cancelLabel}
          </button>
          <button
            type="button"
            className="rounded border border-danger/60 bg-danger/10 px-4 py-2 text-xs uppercase tracking-[0.16em] text-danger hover:bg-danger/20 disabled:opacity-50"
            disabled={pending}
            onClick={onConfirm}
          >
            {pending ? 'Löschen…' : confirmLabel}
          </button>
        </div>
      </div>
    </div>
  )
}
