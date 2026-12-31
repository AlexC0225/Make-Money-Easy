import { useId, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { ChevronLeft, ChevronRight, Minus, Plus, RotateCcw } from 'lucide-react'
import type { Session } from './session'
import './SessionChart.css'

type Bar = Session['bars'][number]
type Point = Bar & { first: number; last: number; slot: number; ma5: number | null; ma20: number | null }
const averages = ['ma5', 'ma20'] as const
const colors = { ma5: 'var(--sc-short)', ma20: 'var(--sc-long)' }
const direction = (delta: number) => delta > 0 ? 'var(--tape-up)' : delta < 0 ? 'var(--tape-down)' : 'var(--tape-muted)'
const clamp = (n: number, min: number, max: number) => Math.max(min, Math.min(max, n))
const standardPrice = new Intl.NumberFormat('zh-TW', { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format
const finePrice = new Intl.NumberFormat('zh-TW', { minimumFractionDigits: 2, maximumFractionDigits: 4 }).format
const price = (n: number) => n < 10 ? finePrice(n) : standardPrice(n)
const volume = new Intl.NumberFormat('zh-TW').format
const compact = new Intl.NumberFormat('zh-TW', { notation: 'compact', maximumFractionDigits: 1 }).format

function groupBars(data: Session, minutes: number) {
  const { session_start: start, session_end: end } = data
  const rows: Point[] = []
  const bars = data.bars.filter(b => b.time >= start && b.time <= end).sort((a, b) => a.time - b.time)
  for (const b of bars) {
    // The closing print belongs to the final multi-minute candle.
    const stamp = minutes > 1 ? Math.min(end - 1, b.time) : b.time
    const slot = Math.floor((stamp - start) / ((minutes || 1) * 60))
    const row = rows.at(-1)
    if (row && row.slot === slot) {
      row.high = Math.max(row.high, b.high)
      row.low = Math.min(row.low, b.low)
      row.close = b.close
      row.last = b.time
      row.volume = row.volume == null || b.volume == null ? null : row.volume + b.volume
    } else {
      rows.push({ ...b, first: b.time, last: b.time, slot, ma5: null, ma20: null })
    }
  }
  const mean = (index: number, count: number) => {
    if (index < count - 1 || rows[index].slot - rows[index - count + 1].slot !== count - 1) return null
    return rows.slice(index - count + 1, index + 1).reduce((sum, b) => sum + b.close, 0) / count
  }
  rows.forEach((row, i) => { row.ma5 = mean(i, 5); row.ma20 = mean(i, 20) })
  return rows
}

export function SessionChart({ data }: { data: Session }) {
  return <Chart key={`${data.market}-${data.symbol}-${data.session_start}`} data={data} />
}

function Chart({ data }: { data: Session }) {
  const frame = useRef<HTMLDivElement>(null)
  const id = useId()
  const [width, setWidth] = useState(800)
  const [period, setPeriod] = useState(0)
  const [lines, setLines] = useState<(typeof averages[number])[]>([])
  const [cursor, setCursor] = useState<number | null>(null)
  const [range, setRange] = useState<[number, number] | null>(null)
  useLayoutEffect(() => {
    const observer = new ResizeObserver(([entry]) => setWidth(Math.max(200, entry.contentRect.width)))
    observer.observe(frame.current!)
    return () => observer.disconnect()
  }, [])

  const clock = useMemo(() => new Intl.DateTimeFormat('zh-TW', {
    hour: '2-digit', minute: '2-digit', hourCycle: 'h23', timeZone: data.timezone,
  }), [data.timezone])
  const time = (unix: number) => clock.format(unix * 1000)
  const market = data.market === 'TW' ? '台北' : '紐約'
  const all = useMemo(() => groupBars(data, period), [data, period])
  const { session_start: start, session_end: end, previous_close: prev } = data
  const [from, to] = range ?? [start, end]
  const duration = to - from
  const interval = (period || 1) * 60
  const stamp = (b: Point) => period ? start + b.slot * interval : b.last
  const rows = all.filter(b => stamp(b) >= from && (stamp(b) < to || (to === end && stamp(b) === end)))
  const last = rows.at(-1)
  const selected = cursor == null ? undefined : rows[cursor]
  const current = selected ?? last
  const reference = prev != null && prev > 0 ? prev : null
  const small = width < 560
  const left = small ? 59 : 73
  const right = width - (small ? 8 : 68)
  const top = 16
  const bottom = small ? 215 : 286
  const volTop = bottom + 22
  const baseline = volTop + (small ? 54 : 72)
  const height = baseline + 32
  const prices = rows.flatMap(b => [b.low, b.high, ...lines.map(key => b[key] ?? b.close)])
  if (reference != null) prices.push(reference)
  const max = prices.length ? Math.max(...prices) : 1
  const min = prices.length ? Math.min(...prices) : 0
  const scale = max < 10 ? 10000 : 100
  const unit = Math.max(1 / scale, (max - min) * 1.12 / (small ? 4 : 6), max * .00015)
  const power = 10 ** Math.floor(Math.log10(unit))
  const step = Math.ceil(([1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10].find(n => n * power >= unit) ?? 10) * power * scale - 1e-9) / scale
  const origin = reference ?? Math.floor(min / step) * step
  const floor = Math.floor((min - origin) / step - .16)
  const ceil = Math.ceil((max - origin) / step + .16)
  const maxVol = Math.max(0, ...rows.map(b => b.volume ?? 0))
  const y = (n: number) => top + (ceil - (n - origin) / step) * (bottom - top) / (ceil - floor)
  const x = (t: number) => left + (right - left) * (t - from) / duration
  const body = clamp((right - left) * interval / duration * .72, .55, 24)
  const px = (b: Point) => {
    if (!period) return x(b.last)
    const t = stamp(b)
    return clamp(x(period === 1 ? t : (t + Math.min(t + interval, end)) / 2), left + body / 2, right - body / 2)
  }
  const minSpacing = duration * (small ? 52 : 85) / (right - left)
  const spacing = ([1, 2, 5, 10, 15, 30, 60, 90, 120].find(n => n * 60 >= minSpacing) ?? 240) * 60
  const ticks = [from]
  for (let t = Math.ceil((from + minSpacing) / spacing) * spacing; t <= to - minSpacing; t += spacing) ticks.push(t)
  ticks.push(to)

  const paths = (key: 'close' | typeof averages[number]) => {
    let d = '', fill = '', begin = 0, tail = 0, previous = -Infinity
    for (const b of rows) {
      const n = b[key]
      if (n == null) continue
      const xx = px(b)
      if (previous + 1 !== b.slot) {
        if (d) fill += `L${tail},${bottom}H${begin}Z`
        begin = xx
      }
      const point = `${previous + 1 === b.slot ? 'L' : 'M'}${xx.toFixed(2)},${y(n).toFixed(2)}`
      d += point
      fill += point
      tail = xx
      previous = b.slot
    }
    return { d, fill: d ? fill + `L${tail},${bottom}H${begin}Z` : '' }
  }
  const trace = paths('close')
  const shift = (a: number, length: number) => {
    const begin = clamp(a, start, end - length)
    setRange(length >= end - start ? null : [begin, begin + length])
    setCursor(null)
  }
  const zoom = (factor: number) => {
    const length = Math.min(end - start, Math.max(8, Math.ceil(duration * factor / interval)) * interval)
    const focus = current ? stamp(current) : (from + to) / 2
    shift(start + Math.round((focus - length / 2 - start) / interval) * interval, length)
  }
  const pointAt = (pointer: number) => {
    if (!rows.length) return
    const index = rows.reduce((best, b, i) => Math.abs(px(b) - pointer) < Math.abs(px(rows[best]) - pointer) ? i : best, 0)
    setCursor(Math.abs(px(rows[index]) - pointer) <= Math.max(6, (right - left) * interval / duration * .55) ? index : null)
  }
  const dateLabel = (b: Point) => time(b.first) + (time(b.first) === time(b.last) ? '' : '–' + time(b.last))
  const tooltip = selected ? `${time(selected.last)}\u2003${price(selected.close)}` : ''
  const tipWidth = 56 + (selected ? price(selected.close).length * 8 : 0)
  return <div className="session-chart" ref={frame}>
    <div className="sc-tools">
      <div role="group" aria-label="分時與分 K" className="sc-interval">
        {[0, 1, 5, 15, 60].map(n => <button type="button" key={n} aria-pressed={period === n}
          onClick={() => { setPeriod(n); setRange(null); setCursor(null) }}>
          {n === 0 ? '一日分時' : n + ' 分K'}
        </button>)}
      </div>
      <div role="group" aria-label="移動平均線" className="sc-ma">
        {averages.map(key => {
          const available = all.some(b => b[key] != null)
          const active = lines.includes(key)
          return <button type="button" key={key} disabled={!available} aria-pressed={active && available}
            title={available ? '切換收盤價移動平均線' : '連續資料不足'}
            onClick={() => setLines(active ? lines.filter(v => v !== key) : [...lines, key])}>
            <i style={{ backgroundColor: colors[key] }} />{key.toUpperCase()}
          </button>
        })}
      </div>
      <div role="group" aria-label="圖表範圍" className="sc-zoom">
        {range && <button type="button" aria-label="往前移" disabled={from <= start} onClick={() => shift(from - duration, duration)}><ChevronLeft size={16} /></button>}
        <button type="button" aria-label="縮小" disabled={!range} onClick={() => zoom(2)}><Minus size={16} /></button>
        <button type="button" aria-label="放大" disabled={duration <= 8 * interval || !all.length} onClick={() => zoom(.5)}><Plus size={16} /></button>
        <button type="button" aria-label="重設為全日" disabled={!range} onClick={() => shift(start, end - start)}><RotateCcw size={14} /></button>
        {range && <button type="button" aria-label="往後移" disabled={to >= end} onClick={() => shift(to, duration)}><ChevronRight size={16} /></button>}
      </div>
    </div>
    {current ? <>
      <div className="sc-reading" aria-live="polite">
        <span>{market} <b>{dateLabel(current)}</b></span>
        <span>開 <b>{price(current.open)}</b></span><span>高 <b>{price(current.high)}</b></span>
        <span>低 <b>{price(current.low)}</b></span><span>收 <b style={{ color: direction(current.close - current.open) }}>{price(current.close)}</b></span>
        <span>量 <b>{current.volume == null ? '—' : volume(current.volume)}</b> 股</span>
        {lines.map(key => current[key] != null && <span key={key} style={{ color: colors[key] }}>{key.toUpperCase()} {price(current[key])}</span>)}
      </div>
      <svg className="sc-plot" width="100%" height={height} role="img" tabIndex={0}
        aria-label={`${market}時間${period ? period + ' 分 K' : '分時走勢'}與成交量，使用左右方向鍵查看各筆行情`}
        onPointerDown={e => pointAt(e.clientX - e.currentTarget.getBoundingClientRect().left)}
        onPointerMove={e => pointAt(e.clientX - e.currentTarget.getBoundingClientRect().left)}
        onPointerLeave={e => { if (e.pointerType !== 'touch') setCursor(null) }}
        onBlur={() => setCursor(null)}
        onKeyDown={e => {
          if (e.key === 'Escape') setCursor(null)
          if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
            e.preventDefault()
            setCursor(clamp((cursor ?? rows.length - 1) + (e.key === 'ArrowLeft' ? -1 : 1), 0, rows.length - 1))
          }
        }}>
        <defs><linearGradient id={id} x1="0" y1="0" x2="0" y2="1">
          <stop stopColor="var(--tape-line)" stopOpacity=".2" /><stop offset="1" stopColor="var(--tape-line)" stopOpacity=".015" />
        </linearGradient></defs>
        {ticks.map((t, i) => <g key={t}>
          <line x1={x(t)} x2={x(t)} y1={top} y2={baseline} stroke="var(--tape-grid)" />
          <text x={x(t)} y={baseline + 21} textAnchor={!i ? 'start' : t === to ? 'end' : 'middle'}>{time(t)}</text>
        </g>)}
        {Array.from({ length: ceil - floor + 1 }, (_, index) => {
          const k = index + floor, n = origin + k * step
          const base = k === 0 && reference != null
          const color = reference == null ? 'var(--tape-muted)' : direction(k)
          return <g key={k}>
            <line x1={left} x2={right} y1={y(n)} y2={y(n)} stroke={base ? 'var(--tape-muted)' : 'var(--tape-grid)'} strokeDasharray={base ? '5 4' : undefined} />
            <text x={left - 7} y={y(n) + 4} textAnchor="end" fill={color}>{price(n)}</text>
            {!small && reference != null && <text x={width - 2} y={y(n) + 4} textAnchor="end" fill={color}>
              {base ? '昨收' : (k > 0 ? '+' : '') + (100 * k * step / reference).toFixed(2) + '%'}
            </text>}
            {small && base && <text x={right - 2} y={y(n) - 5} textAnchor="end">昨收</text>}
          </g>
        })}
        {period === 0 && <>
          <path d={trace.fill} fill={`url(#${id})`} />
          <path d={trace.d} fill="none" stroke="var(--tape-line)" strokeWidth="1.85" strokeLinejoin="round" />
          <circle cx={px(current)} cy={y(current.close)} r="4" fill="var(--tape-line)" stroke="var(--tape-panel)" strokeWidth="1.5" />
        </>}
        <line x1={left} x2={right} y1={baseline} y2={baseline} stroke="var(--tape-grid)" />
        <text x={left - 7} y={volTop + 10} textAnchor="end">成交量</text>
        <text x={left - 7} y={volTop + 28} textAnchor="end">{maxVol > 0 ? compact(maxVol) : '—'}</text>
        {rows.map((b, i) => {
          const color = direction(b.close - b.open)
          const h = maxVol && b.volume ? Math.max(1, b.volume / maxVol * (baseline - volTop)) : 0
          const cx = px(b)
          return <g key={b.time} fill={color}>
            {!period && rows[i - 1]?.slot !== b.slot - 1 && rows[i + 1]?.slot !== b.slot + 1 &&
              <circle cx={cx} cy={y(b.close)} r="2" fill="var(--tape-line)" />}
            {period > 0 && <>
              <line x1={cx} x2={cx} y1={y(b.low)} y2={y(b.high)} stroke={color} />
              <rect x={cx - body / 2} y={y(Math.max(b.open, b.close))} width={body} height={Math.max(1, Math.abs(y(b.open) - y(b.close)))} />
            </>}
            {h > 0 && <rect x={cx - body / 2} y={baseline - h} width={body} height={h} opacity={cursor === i ? 1 : .72} />}
          </g>
        })}
        {lines.map(key => <path key={key} d={paths(key).d} fill="none" stroke={colors[key]} strokeWidth="1.6" />)}
        {selected && <g>
          <g stroke="var(--tape-muted)" strokeDasharray="3 3">
            <line x1={px(selected)} x2={px(selected)} y1={top} y2={baseline} />
            <line x1={left} x2={right} y1={y(selected.close)} y2={y(selected.close)} />
          </g>
          <g transform={`translate(${clamp(px(selected) - tipWidth / 2, left, right - tipWidth)} ${y(selected.close) < 48 ? y(selected.close) + 10 : y(selected.close) - 35})`}>
            <rect width={tipWidth} height="25" rx="3" fill="var(--tape-text)" />
            <text x={tipWidth / 2} y="17" textAnchor="middle" fill="var(--tape-bg)">{tooltip}</text>
          </g>
        </g>}
      </svg>
    </> : <div className="sc-empty">此時段沒有分時資料</div>}
  </div>
}
