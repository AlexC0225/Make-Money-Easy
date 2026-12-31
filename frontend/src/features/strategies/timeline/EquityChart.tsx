import { useId, useState } from 'react'
import { groupFills, number, pct, short, type Event } from './timeline'

type MarkedPosition = {
  id: number, from: number, to: number,
  buy: { date: string, stock_name: string, quantity: number }, sell?: { date: string }
}

type Props<T> = {
  data: { curve: { date: string, equity: number }[], draw: number[], events: Event<T>[] }
  current?: T, values?: number[], label: string, first: number,
  width: number, onSelect: (item: T, group?: Event<T>[]) => void
}

const tickLabel = (v: number) => v >= 1e7 ? number(v / 10000, 0) + '萬' : number(v, v < 1000 ? 2 : 0)
const bound = (value: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, value))

export function EquityChart<T extends MarkedPosition>({ data, current, values, label, first, width, onSelect }: Props<T>) {
  const [hover, point] = useState<number>()
  const [cluster, highlight] = useState<Event<T>[]>()
  const gradient = useId()
  const { curve, events, draw } = data
  const last = curve.length - 1
  const thin = width < 530
  const left = thin ? 60 : 85, right = width - (thin ? 54 : 74), bottom = 222
  const x = (i: number) => left + (right - left) * (i - first) / Math.max(1, last - first)
  const points = curve.slice(first)
  const scale = points.map(p => p.equity).concat(values?.slice(first) ?? [])
  const minimum = Math.min(...scale), maximum = Math.max(...scale)
  const step = Math.max((maximum - minimum) / 4, maximum * .002, .01)
  const mid = (maximum + minimum) / 2
  const y = (v: number) => 138 - (v - mid) * 42 / step
  const trough = draw.slice(first).reduce((j, v, i) => v < draw[j] ? first + i : j, first)
  const limit = Math.max(.01, Math.ceil(-draw[trough] * 100) / 100)
  const dy = (i: number) => 266 - 49 * draw[i] / limit
  const markX = (i: number) => bound(x(i), left + 22, right - 22)
  const lastY = y(curve[last].equity), refY = values && y(values[last])
  const shift = refY != null && Math.abs(refY - lastY) < 16 ? (lastY > refY ? 9 : -9) : 0
  const coordinates = (f: (i: number) => number) =>
    points.map((_, i) => x(i + first).toFixed(2) + ',' + f(i + first).toFixed(2)).join(' ')
  const series = coordinates(i => y(curve[i].equity))
  const risk = coordinates(dy)
  const groups = groupFills(events, first, markX, thin ? 48 : 54)
  const acrossYears = points[0].date.slice(0, 4) !== curve[last].date.slice(0, 4)
  const intervals = Math.max(1, Math.min(last - first, Math.floor((right - left) / (acrossYears ? 86 : 64))))
  const index = (clientX: number, el: Element) =>
    bound(Math.round((clientX - el.getBoundingClientRect().left - left) * (last - first) / (right - left)) + first, first, last)
  const active = hover != null && hover >= first ? hover : undefined
  const focus = active == null ? [] : cluster ?? events.filter(e => e.index === active)
  const start = current && x(Math.max(first, current.from))
  const end = current && x(current.to)
  const pick = (list: Event<T>[], buying?: boolean) => {
    const event = list.find(e => e.buy === buying) ?? list[0]
    if (event) { point(undefined); highlight(undefined); onSelect(event.position, list) }
  }
  return <div className="tl-equity" onPointerLeave={() => { point(undefined); highlight(undefined) }}>
    <svg width="100%" height="350" aria-label="策略資產與從高點回落的幅度" role="img"
      onPointerMove={e => { if (e.pointerType !== 'touch') point(index(e.clientX, e.currentTarget)) }}
      onClick={e => {
        const i = index(e.clientX, e.currentTarget)
        point(i)
        pick(events.filter(t => t.index === i))
      }}>
      <defs><linearGradient id={gradient} x2="0" y2="1">
        <stop offset="0%" stopColor="var(--accent)" stopOpacity=".17"/>
        <stop offset="100%" stopColor="var(--accent)" stopOpacity=".01"/>
      </linearGradient></defs>
      {current && start != null && end != null && <>
        <rect x={start} y="26" width={end - start} height="289" fill="var(--accent)" opacity=".05"/>
        <text x={Math.min(start, (start + end) / 2 - 29)} y="16" fill="var(--rise)" fontWeight="600">
          {current.from < first ? '已持有' : short(current.buy.date) + ' 買'}</text>
        <text x={Math.max(end, (start + end) / 2 + 29)} y="16" fill={current.sell ? 'var(--fall)' : 'var(--accent)'} fontWeight="600">
          {current.sell ? short(current.sell.date) + ' 賣' : '仍持有'}</text>
        {end - start > 87 && <path d={`M${start + 35},12 H${end - 35}`} stroke="var(--accent)" opacity=".55"/>}
        {current.from >= first && <line x1={start} x2={start} y1="24" y2="315" stroke="var(--rise)" strokeDasharray="4 4"/>}
        {current.sell && <line x1={end} x2={end} y1="24" y2="315" stroke="var(--fall)" strokeDasharray="4 4"/>}
      </>}
      {Array.from({ length: first === last ? 1 : intervals + 1 }, (_, k) => {
        const i = first + Math.round(k * (last - first) / intervals)
        return <g key={i}>
          <line x1={x(i)} x2={x(i)} y1="27" y2="315" stroke="var(--line)"/>
          <text x={x(i)} y="337">{acrossYears ? curve[i].date.slice(2).replaceAll('-', '/') : short(curve[i].date)}</text>
        </g>
      })}
      {[-2, -1, 0, 1, 2].map(k => {
        const v = mid + step * k
        return <g key={k}>
          <line x1={left} x2={right} y1={y(v)} y2={y(v)} stroke="var(--line)" strokeDasharray="3 4"/>
          <text x={left - 7} y={y(v) + 4} textAnchor="end">{tickLabel(v)}</text>
        </g>
      })}
      <polygon points={left + ',' + bottom + ' ' + series + ' ' + right + ',' + bottom} fill={`url(#${gradient})`}/>
      {values && refY != null && <>
        <polyline fill="none" stroke="var(--u)" strokeWidth="1.65" strokeDasharray="5 4" points={coordinates(i => y(values[i]))}/>
        <circle cx={right} cy={refY} r="3" fill="var(--u)"/>
        <text x={right + 7} y={refY + 4 - shift} textAnchor="start" fill="var(--u)">{tickLabel(values[last])}</text>
      </>}
      <polyline fill="none" stroke="var(--accent)" strokeWidth="2.15" points={series}/>
      <circle cx={right} cy={lastY} r="3" fill="var(--accent)"/>
      <text x={right + 7} y={lastY + 4 + shift} textAnchor="start" fill="var(--accent)">{tickLabel(curve[last].equity)}</text>
      <line x1={left} x2={right} y1="266" y2="266" stroke="var(--line2)"/>
      <text x={left - 8} y="270" textAnchor="end">回撤</text>
      <text x={left - 8} y="315" textAnchor="end">−{Math.round(limit * 100)}%</text>
      <polygon points={left + ',266 ' + risk + ' ' + right + ',266'} fill="var(--rise)" opacity=".18"/>
      <polyline points={risk} fill="none" stroke="var(--rise)" opacity=".85"/>
      <circle cx={x(trough)} cy={dy(trough)} r="2.5" fill="var(--rise)"/>
      <text x={right + 7} y={dy(trough) + 4} fill="var(--rise)" textAnchor="start">{pct(draw[trough])}</text>
      {groups.map(group => {
        const i = group[0].index
        const cy = y(curve[i].equity)
        const multiDay = i !== group.at(-1)!.index
        const offsets = multiDay ? [cy > 138 ? -26 : 26] : [...new Set(group.map(e => e.buy ? 24 : -24))]
        return offsets.map(offset => <line key={i + '-' + offset} x1={x(i)} y1={cy} x2={markX(i)} y2={cy + offset}
          stroke="var(--dim)" opacity=".65"/>)
      })}
      {groups.flatMap(group => group.map(e => <circle key={e.position.id + '-' + e.index}
        cx={x(e.index)} cy={y(curve[e.index].equity) + (group[0].index !== group.at(-1)!.index ? (e.buy ? 3 : -3) : 0)}
        r={current === e.position ? 4 : 3} fill={e.buy ? 'var(--rise)' : 'var(--fall)'} stroke="var(--panel)"/>))}
      {active != null && <line x1={x(active)} x2={x(active)} y1="26" y2="315" stroke="var(--dim)" strokeDasharray="2 2"/>}
    </svg>
    {groups.map(group => {
      const i = group[0].index
      const dates = curve[i].date + (group.at(-1)!.index === i ? '' : ' 至 ' + curve[group.at(-1)!.index].date)
      if (group.at(-1)!.index !== i) {
        const enter = () => { point(i); highlight(group) }
        const leave = () => { point(undefined); highlight(undefined) }
        return <button key={i} className="tl-mark tl-many"
          style={{ left: markX(i), top: y(curve[i].equity) + (y(curve[i].equity) > 138 ? -26 : 26) }}
          aria-label={dates + ' 共 ' + group.length + ' 筆買賣'} aria-pressed={group.some(e => e.position === current)}
          onPointerEnter={enter} onFocus={enter} onPointerLeave={leave} onBlur={leave}
          onClick={() => pick(group)}>{group.length} 筆</button>
      }
      return [true, false].map(buy => {
        const fills = group.filter(e => e.buy === buy)
        if (!fills.length) return null
        const kind = buy ? '買' : '賣'
        return <button key={i + kind} className={'tl-mark ' + (buy ? 'tl-in' : 'tl-out')}
          style={{ left: markX(i), top: y(curve[i].equity) + (buy ? 24 : -24) }}
          aria-label={dates + ' ' + kind + ' ' + fills.length + ' 筆'} aria-pressed={fills.some(e => e.position === current)}
          onPointerEnter={() => point(i)} onFocus={() => point(i)} onBlur={() => point(undefined)}
          onClick={() => pick(group, buy)}>{kind}{fills.length > 1 && '×' + fills.length}</button>
      })
    })}
    {active != null && <div className="tl-tooltip" style={{
      left: bound(x(active) + (x(active) + 192 > width ? -188 : 12), 0, width - 178), top: 34,
    }}>
      <b>{cluster ? short(curve[active].date) + ' 至 ' + short(curve[cluster.at(-1)!.index].date) + ' · ' + cluster.length + ' 筆' : curve[active].date}</b>
      {!cluster && <>
      <div>策略資產 <b>{number(curve[active].equity)}</b></div>
      {values && <div>{label} <b>{number(values[active])}</b></div>}
      <div>回撤 <b>{pct(draw[active])}</b></div></>}
      {focus.slice(0, 4).map(e => <div key={e.position.id + '-' + e.index}>{cluster && short(curve[e.index].date)}<span className={e.buy ? 'tl-buy' : 'tl-sell'}>{e.buy ? '買進' : '賣出'}</span>
        {e.position.buy.stock_name} {!cluster && number(e.position.buy.quantity) + ' 股'}</div>)}
      {focus.length > 4 && <div>另有 {focus.length - 4} 筆</div>}
    </div>}
  </div>
}
