import { forwardRef } from 'react'

export const Input = forwardRef(function Input(
  { label, error, id, type = 'text', className = '', ...rest },
  ref,
) {
  return (
    <div className="flex flex-col gap-1.5">
      {label && (
        <label
          htmlFor={id}
          className="text-xs uppercase tracking-[0.18em] text-text-muted"
        >
          {label}
        </label>
      )}
      <input
        id={id}
        ref={ref}
        type={type}
        aria-invalid={error ? 'true' : undefined}
        className={`askb-input ${className}`}
        {...rest}
      />
      {error && <p className="text-xs text-danger">{error}</p>}
    </div>
  )
})
