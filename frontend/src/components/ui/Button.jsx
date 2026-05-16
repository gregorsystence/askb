export function Button({ children, type = 'button', className = '', disabled, ...rest }) {
  return (
    <button
      type={type}
      disabled={disabled}
      className={`askb-button-primary px-5 py-2.5 text-sm ${className}`}
      {...rest}
    >
      {children}
    </button>
  )
}
