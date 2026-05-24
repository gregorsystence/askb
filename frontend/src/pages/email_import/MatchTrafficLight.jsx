export function MatchTrafficLight({ status }) {
  const normalized = String(status || 'pending')
  const color =
    normalized === 'match'
      ? '#16a34a'
      : normalized === 'no_match'
        ? '#dc2626'
        : '#ca8a04'
  const label =
    normalized === 'match' ? 'Match' : normalized === 'no_match' ? 'Kein Match' : 'Ausstehend'
  return (
    <span
      title={label}
      style={{
        display: 'inline-block',
        width: 10,
        height: 10,
        borderRadius: '50%',
        backgroundColor: color,
        marginLeft: 6,
        verticalAlign: 'middle',
      }}
    />
  )
}
