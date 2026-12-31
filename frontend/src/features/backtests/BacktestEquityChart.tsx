import { memo, useState } from 'react'
import {
  Brush,
  CartesianGrid,
  ComposedChart,
  Legend,
  Line,
  ReferenceDot,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'

import type { BacktestResult, BacktestTrade } from '../../api/contracts'
import { formatCurrency, formatNumber } from '../../shared/format'
import { TradeMarker } from './TradeMarker'

type BacktestEquityChartProps = {
  compact?: boolean
  equityCurve: BacktestResult['result']['equity_curve']
  trades: BacktestTrade[]
  comparison?: { name: string; initial: number; closes: ReadonlyMap<string, number> }
}

type EquityChartRow = BacktestResult['result']['equity_curve'][number] & {
  chart_date: string
  reference?: number
  referenceName?: string
  fills?: BacktestTrade[]
}

type EquityTooltipProps = {
  active?: boolean
  showFills?: boolean
  payload?: Array<{ payload: EquityChartRow }>
}

function formatAxisDate(value: string) {
  return value.replace(/-/g, '/').slice(2)
}

function EquityTooltip({ active, payload, showFills }: EquityTooltipProps) {
  if (!active || !payload?.length) {
    return null
  }

  const row = payload[0].payload
  const fills = row.fills ?? []
  const buys = fills.filter(trade => trade.side === 'BUY').length
  return (
    <div className="chart-tooltip">
      <strong>{row.chart_date}</strong>
      <p>總資產 {formatCurrency(row.equity)}</p>
      {row.reference != null && <p>{row.referenceName} {formatCurrency(row.reference)}</p>}
      <p>現金 {formatCurrency(row.cash ?? 0)}</p>
      <p>持股市值 {formatCurrency(row.holdings_value ?? 0)}</p>
      <p>持倉檔數 {formatNumber(row.open_positions ?? 0)}</p>
      {fills.length > 0 && (showFills ? <>
        {fills.slice(0, 3).map((trade, index) => <p key={index}>
          {trade.stock_name || trade.stock_code} 開盤{trade.side === 'BUY' ? '買入' : '賣出'} {formatNumber(trade.quantity)} 股 × {formatNumber(trade.price)}
          {trade.signal_date && <><br />{trade.signal_date} 收盤訊號</>}
        </p>)}
        {fills.length > 3 && <p>另有 {fills.length - 3} 筆，詳見交易明細</p>}
      </> : <p>當日交易 {formatNumber(buys)} 買 / {formatNumber(fills.length - buys)} 賣</p>)}
    </div>
  )
}

export const BacktestEquityChart = memo(function BacktestEquityChart({ equityCurve, trades, compact = false, comparison }: BacktestEquityChartProps) {
  const [width, setWidth] = useState(0)
  const tradesByDate = new Map<string, BacktestTrade[]>()
  for (const trade of trades) {
    const current = tradesByDate.get(trade.date) ?? []
    current.push(trade)
    tradesByDate.set(trade.date, current)
  }

  const points = equityCurve
    .map((item) => ({
      ...item,
      chart_date: item.phase === 'initial' ? `${item.date} 起始` : item.date,
      reference: item.phase === 'initial' ? comparison?.initial : comparison?.closes.get(item.date),
      referenceName: comparison?.name,
      fills: item.phase === 'initial' ? undefined : tradesByDate.get(item.date),
    }))
    .sort((left, right) => left.date.localeCompare(right.date))

  if (points.length === 0) {
    return <div className="empty-card">目前沒有可顯示的投組權益曲線。</div>
  }

  const equities = points.map((item) => item.equity)
  const minEquity = Math.min(...equities)
  const maxEquity = Math.max(...equities)
  const first = points[0]
  const latest = points[points.length - 1]
  const showFills = compact && first.phase === 'initial'
  const step = (width - 110) / Math.max(1, points.length - 1)
  const markers = showFills && (['BUY', 'SELL'] as const).flatMap(side => {
    // A portfolio can both buy and sell multiple stocks on the same day.
    const events = points.flatMap((point, index) => point.fills?.some(t => t.side === side) ? [index] : [])
    return events.map((index, i) => {
      const gap = Math.min(index - (events[i - 1] ?? -Infinity), (events[i + 1] ?? Infinity) - index)
      const { date, equity } = points[index]
      return <ReferenceDot key={date + side} x={date} y={equity}
        shape={({ cx, cy }) => <g data-tw-trade={side} transform={`translate(${cx},${cy})`}>
          <TradeMarker side={side} compact={gap * step < 24} />
        </g>} />
    })
  })

  return (
    <div className="backtest-chart-card">
      {!compact && <>
      <div className="backtest-chart-head">
        <div>
          <strong>資產與現金變化</strong>
          <p>依回測當時記錄的日期呈現資產總額、現金部位與持股市值。</p>
        </div>
      </div>

      <div className="chart-summary-grid">
        <article className="chart-summary-card">
          <span>最低權益</span>
          <strong>{formatCurrency(minEquity)}</strong>
        </article>
        <article className="chart-summary-card">
          <span>最高權益</span>
          <strong>{formatCurrency(maxEquity)}</strong>
        </article>
        <article className="chart-summary-card">
          <span>最新權益</span>
          <strong>{formatCurrency(latest.equity)}</strong>
        </article>
        <article className="chart-summary-card">
          <span>交易次數</span>
          <strong>{formatNumber(trades.length)}</strong>
        </article>
      </div>

      </>}
      <div className="chart-surface">
        <ResponsiveContainer width="100%" height={compact ? 300 : 420} onResize={showFills ? setWidth : undefined}>
          <ComposedChart data={points} margin={{ top: showFills ? 28 : 12, right: 16, bottom: compact ? 0 : 24, left: 0 }}>
            <CartesianGrid stroke="var(--line,rgba(16, 46, 42, 0.08))" strokeDasharray="4 4" vertical={false} />
            <XAxis
              dataKey="chart_date"
              minTickGap={36}
              tickMargin={showFills ? 24 : 2}
              height={showFills ? 48 : 30}
              tickFormatter={formatAxisDate}
              tick={{ fill: 'var(--dim,#5b756f)', fontSize: 12 }}
              tickLine={false}
              axisLine={false}
            />
            <YAxis
              domain={comparison ? ['auto', 'auto'] : undefined}
              tickFormatter={(value: number) => formatCurrency(value)}
              tick={{ fill: 'var(--dim,#5b756f)', fontSize: 12 }}
              tickLine={false}
              axisLine={false}
              width={92}
            />
            <Tooltip content={<EquityTooltip showFills={showFills} />} cursor={{ stroke: 'var(--line2,rgba(17, 49, 45, 0.18))', strokeWidth: 1 }} />
            <Legend wrapperStyle={{ fontSize: '12px' }} />
            <Line
              isAnimationActive={false}
              type="linear"
              dataKey="equity"
              name="總資產"
              stroke="var(--accent,#11312d)"
              strokeWidth={3}
              dot={false}
              activeDot={{ r: 5, fill: 'var(--accent,#11312d)', stroke: 'var(--panel,#fffaf1)', strokeWidth: 2 }}
            />
            {comparison ? (
              <Line isAnimationActive={false} type="linear" dataKey="reference" name={comparison.name}
                stroke="var(--u,#829fc8)" strokeDasharray="6 4" strokeWidth={2} dot={false} />
            ) : <>
              <Line isAnimationActive={false} type="linear" dataKey="cash" name="現金"
                stroke="var(--u,#0c7c59)" strokeWidth={2} dot={false} />
              <Line isAnimationActive={false} type="linear" dataKey="holdings_value" name="持股市值"
                stroke="var(--ink,#b07a24)" strokeWidth={2} dot={false} />
            </>}
            {markers}
            {points.length > 32 && <Brush
              dataKey="chart_date"
              height={28}
              stroke="var(--subtle,#5f7b74)"
              travellerWidth={10}
              fill="var(--soft,rgba(17, 49, 45, 0.05))"
              tickFormatter={formatAxisDate}
            />}
          </ComposedChart>
        </ResponsiveContainer>
      </div>

      {!comparison && <p className="muted-text">
        {first.date} ~ {latest.date}，權益區間 {formatCurrency(minEquity)} 到 {formatCurrency(maxEquity)}，共
        {formatNumber(points.filter((point) => point.phase !== 'initial').length)} 個收盤估值。
      </p>}
    </div>
  )
})
