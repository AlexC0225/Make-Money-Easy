/** Each trade points at the simulated equity mark, with buys below and sells above. */
export function TradeMarker({ side, compact }: { side: 'BUY' | 'SELL'; compact: boolean }) {
  const buy = side === 'BUY'
  const color = buy ? 'var(--rise,#b33829)' : 'var(--fall,#2960ad)'
  const panel = 'var(--panel,#fffefa)'
  return <g fill={color}>
    <circle r={2.5} stroke={panel} />
    <path d={buy ? 'M0 3 L-4 9 H4 Z' : 'M0 -3 L-4 -9 H4 Z'} />
    {!compact && <g transform={buy ? 'translate(0,17)' : 'translate(0,-17)'}>
      <rect x={-10} y={-9} width={20} height={18} rx={3} />
      <text textAnchor="middle" y={4} fontSize={12} fontWeight={600} fill={panel}>{buy ? '買' : '賣'}</text>
    </g>}
  </g>
}
