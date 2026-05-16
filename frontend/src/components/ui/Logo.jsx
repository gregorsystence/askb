export function Logo({ size = 36 }) {
  const h = size
  const w = Math.round(size * 2.8)

  return (
    <div className="flex items-center gap-3 select-none">
      <img
        src="/logo_web.png"
        alt="ASKB Anlagenservice"
        width={w}
        height={h}
        className="shrink-0 object-contain"
      />
    </div>
  )
}
