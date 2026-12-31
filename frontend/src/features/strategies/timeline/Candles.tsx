import { useState } from 'react'
import type { ReplayBar } from '../../../api/strategyValidation'
import { number, price, short, type Position, type Timeline } from './timeline'

const guides: Record<string, string[]> = {
  sma200_trend: ['200 日均線'], donchian_20_10: ['前 20 日高', '前 10 日低'],
  momentum_12_1: ['21 日前收', '252 日前收'],
}

type Props = { position: Position, data: Timeline, bars: ReplayBar[], strategy: string }
export function Candles({ position: t, data, bars, strategy }: Props) {
  const [hover, point] = useState<number>()
  const start = Math.max(0, t.from - 10)
  const byDate = new Map(bars.map(bar => [bar.date, bar]))
  const rows = data.curve.slice(start, t.to + 11).map(p => byDate.get(p.date))
  const labels = guides[strategy] ?? []
  if (!rows.some(Boolean)) return <p>沒有可核對的個股日線。下方仍保留模擬成交。</p>
  const values = rows.flatMap(b => b ? [b.low, b.high, ...b.lines] : [])
  values.push(price(t.buy), t.price ?? price(t.buy))
  const low = Math.min(...values), high = Math.max(...values)
  const delta = 304 / rows.length
  const x = (i: number) => delta * (i + .5)
  const y = (v: number) => high === low ? 90 : 28 + (high - v) / (high - low) * 115
  const a = x(t.from - start), z = x(t.to - start)
  const bar = hover != null && rows[hover]
  function inspect(el: Element, px: number) {
    const box = el.getBoundingClientRect()
    const i = Math.floor((px - box.left) * 356 / box.width / delta)
    point(i < 0 || i >= rows.length ? undefined : i)
  }
  return <>
    <div className="tl-flex tl-small">個股日 K
      <span>{labels.map((label, i) => <span key={i} className={i ? 'tl-series tl-compare' : 'tl-series'}>{label}</span>)}</span>
    </div>
    <div className="tl-candles">
      <svg viewBox="0 0 356 176" role="img" aria-label={t.buy.stock_name + ' 買賣日 K 線'}
        onPointerMove={e => inspect(e.currentTarget, e.clientX)} onPointerLeave={() => point(undefined)}
        onClick={e => inspect(e.currentTarget, e.clientX)}>
        <rect x={a} y="19" width={z - a} height="135" fill="var(--accent)" opacity=".04"/>
        {(low === high ? [low] : [low, (low + high) / 2, high]).map(v => <g key={v}>
          <line x2="304" y1={y(v)} y2={y(v)} stroke="var(--line)" strokeDasharray="3 3"/>
          <text x="356" y={y(v) + 4} textAnchor="end">{number(v)}</text>
        </g>)}
        {rows.map((b, i) => {
          if (!b) return null
          const color = b.close >= b.open ? 'var(--rise)' : 'var(--fall)'
          return <g key={i} fill={color}>
            <line x1={x(i)} x2={x(i)} y1={y(b.high)} y2={y(b.low)} stroke={color} strokeWidth={Math.min(1, delta)}/>
            <rect x={x(i) - delta * .32} width={delta * .64} y={Math.min(y(b.open), y(b.close))} height={Math.max(1, Math.abs(y(b.close) - y(b.open)))}/>
          </g>
        })}
        {labels.map((_, j) => <path key={j} stroke={j ? 'var(--u)' : 'var(--accent)'} strokeWidth="1.45"
          strokeDasharray={j ? '4 3' : undefined} fill="none" d={rows.map((b, i) => b?.lines[j] == null ? ''
            : (rows[i-1]?.lines[j] == null ? 'M' : 'L') + x(i) + ',' + y(b.lines[j])).join(' ')}/>)}
        {[a, z].map((cx, k) => {
          const color = !k ? 'var(--rise)' : t.sell ? 'var(--fall)' : 'var(--accent)'
          const centre = Math.min(301, Math.max(44, (a + z) / 2))
          const label = k ? Math.max(cx, centre + 24) : Math.max(19, Math.min(cx, centre - 24))
          const value = k ? t.price : price(t.buy)
          return <g key={k} fill={color}>
            <line x1={cx} x2={cx} y1="20" y2="153" stroke={color} strokeDasharray="2 3"/>
            <text x={label} y="13" fontWeight="600">{!k ? '買進' : t.sell ? '賣出' : '期末'}</text>
            <text x={label} y="170">{short(data.curve[k ? t.to : t.from].date)}</text>
            {value != null && <circle cx={cx} cy={y(value)} r="3.9" stroke="var(--panel)" strokeWidth="1.4"/>}
          </g>
        })}
        {hover != null && <line x1={x(hover)} x2={x(hover)} y1="19" y2="153" stroke="var(--ink)" strokeDasharray="1 2"/>}
      </svg>
      {hover != null && <div className="tl-tooltip">
        <b>{data.curve[start + hover].date}</b>
        {bar ? <>
          <div>{['開', '高', '低', '收'].map((k, n) => <span key={k}>{k} {number([bar.open, bar.high, bar.low, bar.close][n])}</span>)}</div>
          <div>{labels.map((label, i) => <span key={label}>{label} {number(bar.lines[i])}</span>)}</div>
        </> : ' 當日缺少有效日線'}
      </div>}
    </div>
    {rows.some(b => !b) && <small>空白處缺少有效日線，指標中斷時不補值。</small>}
  </>
}
