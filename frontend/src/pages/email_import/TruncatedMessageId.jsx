import { useState } from 'react'

export function TruncatedMessageId({ value, maxLength = 24 }) {
  const [expanded, setExpanded] = useState(false)
  const text = String(value || '').trim()
  if (!text) return <span className="text-text-primary">—</span>
  const truncated = text.length > maxLength ? `${text.slice(0, maxLength)}…` : text
  const display = expanded ? text : truncated
  const canToggle = text.length > maxLength

  return (
    <span
      className={`break-all text-text-primary ${canToggle ? 'cursor-pointer' : ''}`}
      title={canToggle ? 'Klicken zum Aufklappen' : undefined}
      onClick={(event) => {
        if (!canToggle) return
        event.stopPropagation()
        setExpanded((prev) => !prev)
      }}
      onKeyDown={(event) => {
        if (!canToggle) return
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault()
          event.stopPropagation()
          setExpanded((prev) => !prev)
        }
      }}
      role={canToggle ? 'button' : undefined}
      tabIndex={canToggle ? 0 : undefined}
    >
      {display}
    </span>
  )
}
