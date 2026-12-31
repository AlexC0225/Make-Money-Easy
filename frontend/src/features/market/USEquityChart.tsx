import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { CartesianGrid, Line, LineChart, ReferenceDot, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { request } from '../../api/client'
import { formatPercent } from '../../shared/format'
import { TradeMarker } from '../backtests/TradeMarker'
import { price, type TechnicalBar } from './technicals'
import type { Study } from './USResearch'

type ReferenceBar = Pick<TechnicalBar, 'trade_date' | 'open_price' | 'close_price'>
type Reference = { symbol: string; source: 'yahoo'; bars: ReferenceBar[] }
type Point = Study['performance']['curve'][number]
type Trade = Study['performance']['trades'][number]
const tick = { fontSize: 11, fill: 'var(--dim,#525d70)' }

// Match actual sessions only. A missing day must never shift or silently shorten the comparison.
function alignPrices(bars: ReferenceBar[], curve: Point[], capital: number) {
  const byDate = new Map(bars.map(bar => [bar.trade_date, bar]))
  const open = byDate.get(curve[0].date)?.open_price
  if (!open || open <= 0) return null
  const values = []
  for (const point of curve) {
    const close = byDate.get(point.date)?.close_price
    if (!close || close <= 0) return null
    values.push(capital * close / open)
  }
  return values
}

function Readout({ point, trade, symbol }: { point: Point & { reference?: number }; trade?: Trade; symbol: string }) {
  return <div className="us-curve__readout">
    <strong>{point.date}</strong>
    <div>策略 {price(point.equity)}</div>
    {point.reference != null && <div>{symbol} {price(point.reference)}</div>}
    {trade && <div className={trade.side === 'BUY' ? 'rise' : 'fall'}>
      開盤{trade.side === 'BUY' ? '買入' : '賣出'} {trade.quantity} 股 × {price(trade.price)}
      <br />{trade.signal_date} 收盤訊號
    </div>}
  </div>
}

function difference(value: number) {
  const points = Math.abs(value * 100).toFixed(2)
  return points === '0.00' ? '表現相同' : (value > 0 ? '領先 ' : '落後 ') + points + ' 個百分點'
}

export function USEquityChart({ study }: { study: Study }) {
  const [symbol, setSymbol] = useState('SPY')
  const [width, setWidth] = useState(0)
  const { capital, performance: { curve, trades, total_return: strategyReturn } } = study
  const reuse = study.source === 'yahoo' && study.code === symbol
  const market = useQuery({
    queryKey: ['us-research', 'reference', symbol],
    queryFn: ({ signal }) => request<Reference>('/us-research/reference', { params: { symbol }, signal }),
    enabled: !!symbol && !reuse, staleTime: 300_000, retry: false, refetchOnWindowFocus: false,
  })
  const bars = reuse ? study.bars : market.data?.bars
  const values = symbol && bars ? alignPrices(bars, curve, capital) : null
  const referenceReturn = values ? values[values.length - 1] / capital - 1 : null
  const points = [
    { date: '期初', equity: capital, reference: values ? capital : undefined },
    ...curve.map((row, i) => ({ ...row, reference: values?.[i] })),
  ]
  const events = new Map(trades.map(trade => [trade.date, trade]))
  const markers = points.map((row, index) => ({ ...row, index })).filter(row => events.has(row.date))
  const step = (width - 100) / curve.length
  return <section className="us-curve" aria-label="美股資產變化">
    <div className="us-curve__head">
      <h4>資產變化 · USD</h4>
      <label>比較基準<select value={symbol} onChange={event => setSymbol(event.target.value)}>
        <option value="SPY">SPY</option><option value="QQQ">QQQ</option><option value="">關閉</option>
      </select></label>
    </div>
    <ResponsiveContainer width="100%" height={290} onResize={setWidth}>
      <LineChart data={points} margin={{ top: 28, right: 18, bottom: 4, left: 0 }}>
        <CartesianGrid vertical={false} strokeDasharray="3 4" stroke="var(--line2,#dcdcd8)" />
        <XAxis dataKey="date" tick={tick} minTickGap={24} tickMargin={24} height={47} padding={{left: 12, right: 0}}
          tickFormatter={date => date === '期初' ? date : date.slice(2).replaceAll('-', '/')} />
        <YAxis domain={['auto', 'auto']} width={68} tick={tick} tickFormatter={n => Number(n).toLocaleString('zh-TW')} />
        <Tooltip isAnimationActive={false} content={({ active, payload }) => {
          const point = payload?.[0]?.payload
          return active && point ? <Readout point={point} symbol={symbol} trade={events.get(point.date)} /> : null
        }} />
        {values && <Line dataKey="reference" name={symbol} stroke="var(--u,#926c55)" strokeWidth={2}
          strokeDasharray="6 4" dot={false} isAnimationActive={false} />}
        <Line dataKey="equity" name="策略" stroke="var(--accent,#234c99)" strokeWidth={2.25}
          dot={false} isAnimationActive={false} />
        {markers.map(({ date, equity, index }, i) => {
          // This single-position simulation alternates buys and sells. Labels occupy opposite sides.
          const gap = Math.min(index - (markers[i - 2]?.index ?? -Infinity), (markers[i + 2]?.index ?? Infinity) - index)
          return <ReferenceDot key={date} x={date} y={equity}
            shape={({ cx, cy }) => <g data-us-trade={events.get(date)!.side} transform={'translate(' + cx + ',' + cy + ')'}>
              <TradeMarker side={events.get(date)!.side} compact={gap * step < 24} />
            </g>} />
        })}
      </LineChart>
    </ResponsiveContainer>
    <div className="us-curve__legend">
      <span>策略 {formatPercent(strategyReturn)}</span>
      {referenceReturn != null && <>
        <span>{symbol} {formatPercent(referenceReturn)}</span>
        <strong>{difference(strategyReturn - referenceReturn)}</strong>
      </>}
    </div>
    {symbol && (values
      ? <small>Yahoo Finance · {symbol} 以相同本金按首日開盤至每日收盤的價格比例換算，未計交易成本、股息與整股限制。</small>
      : <small role="status">{market.isFetching ? '正在讀取 ' + symbol + '…'
        : market.isError ? 'Yahoo Finance 暫時無法提供 ' + symbol + ' 日線。'
        : 'Yahoo Finance 的 ' + symbol + ' 近兩年日線無法涵蓋所有回測日期，已略過比較。'}
        {market.isError && !market.isFetching && <button type="button" onClick={() => market.refetch()}>重試比較</button>}
      </small>)}
  </section>
}
