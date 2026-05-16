export function Card({ children, className = '', title, subtitle }) {
  return (
    <section className={`askb-card p-5 ${className}`}>
      {(title || subtitle) && (
        <header className="mb-4">
          {title && (
            <h2 className="font-display text-base tracking-[0.16em] uppercase text-text-primary">
              {title}
            </h2>
          )}
          {subtitle && (
            <p className="mt-1 text-xs text-text-muted">{subtitle}</p>
          )}
        </header>
      )}
      {children}
    </section>
  )
}
