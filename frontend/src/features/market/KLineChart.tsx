import { useEffect, useId, useRef, useState } from 'react'
import { ArrowLeft, ArrowRight } from 'lucide-react'
import { currentPriceLevel, price, type TechnicalBar, type TechnicalReview } from './technicals'

const averages = {
  ma5: '#c17426', ma10: 'var(--ma10,#39586b)', ma20: '#416eb0',
  ma60: '#8a579d', ma120: 'var(--ma120,#287663)', ma200: 'var(--ma200,#685b49)',
}
type Average = keyof typeof averages
const averageKeys = Object.keys(averages) as Average[]
const timeframes = [20, 60, 120, 0]
const formatVolume = (n: number | null) => n == null ? '—' : n.toLocaleString('zh-TW')

function isCandle(bar: TechnicalBar) {
  const { open_price: open, close_price: close, low_price: low, high_price: high } = bar
  return open != null && close != null && high != null && low != null && low > 0 &&
    low <= Math.min(open, close) && high >= Math.max(open, close)
}

function seriesPath(bars: TechnicalBar[], key: Average | 'volume_ma20', x: (i: number) => number, y: (price: number) => number) {
  let line = ''
  let penDown = false
  bars.forEach((bar, index) => {
    const value = bar[key]
    if (value == null) {
      penDown = false
    } else {
      line += `${penDown ? 'L' : 'M'}${x(index).toFixed(2)},${y(value).toFixed(2)} `
      penDown = true
    }
  })
  return line
}

type ChartReview = Pick<TechnicalReview, 'entry' | 'bars' | 'strategy'>
  & Partial<Pick<TechnicalReview, 'holding' | 'holding_strategy'>>

export function KLineChart({ review }: { review: ChartReview }) {
  const { entry, holding, bars, strategy } = review
  const frame = useRef<HTMLDivElement>(null)
  const helpId = useId()
  const [width, setWidth] = useState(800)
  useEffect(() => {
    const observer = new ResizeObserver(([item]) => setWidth(Math.max(180, item.contentRect.width)))
    if (frame.current) observer.observe(frame.current)
    return () => observer.disconnect()
  }, [])
  const [period, setPeriod] = useState(60)
  const [offset, setOffset] = useState(0)
  const [cursor, setCursor] = useState<number | null>(null)
  const [active, setActive] = useState<Average[]>(() => strategy === 'sma200_trend' ? ['ma200'] : [])

  const count = period || bars.length
  const maxOffset = Math.max(0, bars.length - count)
  const end = bars.length - Math.min(maxOffset, offset)
  const rows = bars.slice(Math.max(0, end - count), end)
  const index = Math.min(cursor ?? rows.length - 1, rows.length - 1)
  const bar = rows[index]
  const assessment = holding ?? entry
  const exitStrategy = review.holding_strategy?.strategy_name ?? strategy
  // Price lines only apply to the last analysed day. Hide them during historical panning.
  const latestLevels = [
    { title: entry?.trigger_label, value: currentPriceLevel(strategy, entry?.trigger), colour: 'var(--accent,#9e600c)' },
    { title: assessment?.structure_label, value: currentPriceLevel(exitStrategy, assessment?.structure_level), colour: 'var(--fall,#416eb0)' },
    { title: '進場參考價', value: holding?.entry_price, colour: 'var(--dim,#4b5752)' },
  ].filter((level, i, all) => level.value != null && level.value > 0 && all.findIndex(item => item.value === level.value) === i)
  const levels = end < bars.length ? [] : latestLevels
  const validRows = rows.filter(isCandle)
  const prices = [
    ...validRows.flatMap(item => [item.low_price!, item.high_price!]),
    ...rows.flatMap(item => active.map(key => item[key])).filter((value): value is number => value != null),
    ...levels.map(item => item.value!),
  ]
  const low = prices.length ? Math.min(...prices) : 0
  const high = prices.length ? Math.max(...prices) : 1
  const padding = Math.max((high - low) * .075, high * .003)
  const span = high - low + 2 * padding
  const maxVolume = Math.max(1, ...rows.flatMap(item => [item.volume ?? 0, item.volume_ma20 ?? 0]))
  const narrow = width < 560
  const left = 6
  const right = width - (narrow ? 54 : 68)
  const top = 14
  const bottom = narrow ? 217 : 270
  const volumeTop = bottom + 24
  const baseline = volumeTop + (narrow ? 56 : 74)
  const height = baseline + 29
  const step = (right - left) / Math.max(1, rows.length)
  const x = (i: number) => left + (i + .5) * step
  const y = (p: number) => top + (high + padding - p) * (bottom - top) / span
  const volY = (amount: number) => baseline - (baseline - volumeTop) * amount / maxVolume
  const body = Math.max(.8, Math.min(step * .68, 18))
  const tickCount = Math.max(1, Math.min(rows.length, Math.floor((right - left) / 88)))
  const ticks = Array.from({ length: tickCount }, (_, i) => Math.floor(i * (rows.length - 1) / Math.max(1, tickCount - 1)))
  function pointAt(px: number) {
    setCursor(Math.max(0, Math.floor((px - left) / step)))
  }
  const scrollTo = (newOffset: number) => { setCursor(null); setOffset(Math.min(maxOffset, Math.max(0, newOffset))) }

  return <div className="daily-chart" ref={frame}>
    <div className="daily-chart__controls">
      <div role="group" aria-label="顯示交易日數" className="daily-chart__switch">
        {timeframes.map(days => <button type="button" aria-pressed={period === days} key={days}
          onClick={() => { setPeriod(days); setOffset(0); setCursor(null) }}>{days ? `${days} 日` : '全部'}</button>)}
      </div>
      <span style={{ color: 'var(--dim,#536c66)' }}>
        <span style={{ color: 'var(--rise,#c3473d)' }}>收高於開</span> · <span style={{ color: 'var(--fall,#0b805e)' }}>收低於開</span>
        {' · '}{rows[0]?.trade_date} — {rows.at(-1)?.trade_date}
      </span>
    </div>
    <div className="daily-chart__legend" role="group" aria-label="切換均線">
      {averageKeys.map(key => <button type="button" key={key} aria-pressed={active.includes(key)}
        disabled={!rows.some(row => row[key] != null)}
        onClick={() => setActive(current => current.includes(key) ? current.filter(item => item !== key) : [...current, key])}>
        <span><i style={{ background: averages[key] }} />{key.toUpperCase()}</span>
        {active.includes(key) && <span className="daily-chart__average"> {price(bar?.[key])}</span>}
      </button>)}
    </div>
    {bar && <div className="daily-chart__quote" aria-label="游標行情">
      <strong>{bar.trade_date}</strong>
      <span>開 {price(bar.open_price)}</span><span>高 {price(bar.high_price)}</span>
      <span>低 {price(bar.low_price)}</span><span>收 {price(bar.close_price)}</span>
      <span>量 {formatVolume(bar.volume)} 股</span>
      <span><i style={{ background: '#967440' }} /> <span>20 日均量</span> {formatVolume(bar.volume_ma20)}</span>
    </div>}
    {validRows.length ? <svg role="img" aria-label="日 K 線與成交量" tabIndex={0} width="100%" height={height}
      aria-describedby={helpId}
      onPointerDown={event => pointAt(event.clientX - event.currentTarget.getBoundingClientRect().left)}
      onPointerMove={event => pointAt(event.clientX - event.currentTarget.getBoundingClientRect().left)}
      onPointerLeave={event => { if (event.pointerType !== 'touch') setCursor(null) }}
      onKeyDown={event => {
        if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
          event.preventDefault()
          setCursor(Math.min(rows.length - 1, Math.max(0, index + (event.key === 'ArrowLeft' ? -1 : 1))))
        }
      }}>
      {Array.from({ length: 5 }, (_, i) => {
        const value = high + padding - span * i / 4
        return <g key={i}><line x1={left} x2={right} y1={y(value)} y2={y(value)} stroke="var(--axis,#dbe4df)" />
          <text textAnchor="end" x={width - 2} y={y(value) + 4}>{price(value)}</text></g>
      })}
      {ticks.map((i, n) => <g key={i}>
        <line x1={x(i)} x2={x(i)} y1={top} y2={baseline} stroke="var(--line,#e8ede9)" />
        <text x={x(i)} y={baseline + 20} textAnchor={!n ? 'start' : n === ticks.length - 1 ? 'end' : 'middle'}>
          {rows[i]?.trade_date.slice(period || rows.length < 240 ? 5 : 2).replaceAll('-', '/')}
        </text>
      </g>)}
      <line x1={left} x2={right} y1={baseline} y2={baseline} stroke="var(--axis,#dbe4df)" />
      <text textAnchor="end" x={width - 2} y={volumeTop + 8}>成交量</text>
      {rows.map((item, i) => {
        if (!isCandle(item)) return <text key={item.trade_date} x={x(i)} y={bottom} textAnchor="middle">×</text>
        const open = item.open_price!
        const close = item.close_price!
        const colour = close > open ? 'var(--rise,#c3473d)' : close < open ? 'var(--fall,#0b805e)' : '#657872'
        return <g key={item.trade_date} data-candle={item.trade_date} fill={colour}>
          <line x1={x(i)} x2={x(i)} y1={y(item.high_price!)} y2={y(item.low_price!)} stroke={colour} />
          <rect x={x(i) - body / 2} y={y(Math.max(open, close))} width={body} height={Math.max(1.3, Math.abs(y(open) - y(close)))} />
          {item.volume != null && <rect x={x(i) - body / 2} y={volY(item.volume)} width={body} height={baseline - volY(item.volume)} opacity=".63" />}
        </g>
      })}
      {active.map(key => <path key={key} d={seriesPath(rows, key, x, y)} fill="none" stroke={averages[key]} strokeWidth="1.65" />)}
      <path d={seriesPath(rows, 'volume_ma20', x, volY)} fill="none" stroke="#967440" strokeWidth="1.5" />
      {levels.map(level => <line key={level.title} x1={left} x2={right} y1={y(level.value!)} y2={y(level.value!)}
        stroke={level.colour} strokeWidth="1.5" strokeDasharray="5 4" />)}
      {cursor != null && <g>
        <line x1={x(index)} x2={x(index)} y1={top} y2={baseline} stroke="var(--ink,#25423c)" strokeDasharray="2 3" />
        {bar?.close_price != null && <circle cx={x(index)} cy={y(bar.close_price)} r={4} fill="var(--ink,#25423c)" stroke="white" />}
      </g>}
    </svg> : <p className="empty-card">這段期間沒有完整的日 K 線。</p>}
    {levels.length > 0 && <div className="daily-chart__levels">{levels.map(level =>
      <span key={level.title} style={{ color: level.colour }}><i />{level.title} <strong>{price(level.value)}</strong></span>
    )}</div>}
    {maxOffset > 0 && <div className="daily-chart__pan">
      <button type="button" disabled={offset >= maxOffset} onClick={() => scrollTo(offset + count)} aria-label="較早行情"><ArrowLeft size={16} /></button>
      <input type="range" aria-label="移動日線區間" min={0} max={maxOffset} value={Math.max(0, maxOffset - offset)}
        onChange={event => scrollTo(maxOffset - Number(event.currentTarget.value))} />
      <button type="button" disabled={!offset} onClick={() => scrollTo(offset - count)} aria-label="較新行情"><ArrowRight size={16} /></button>
    </div>}
    <small id={helpId}>點一下或移動游標查看當日行情，聚焦後用 ← → 逐日檢視。{latestLevels.length > 0 && (offset ? '回到最新區間可查看價位線。' : '虛線為分析日價位。')}
      {validRows.length !== rows.length && ' × 表示當日價量不完整，未補價。'}</small>
  </div>
}
