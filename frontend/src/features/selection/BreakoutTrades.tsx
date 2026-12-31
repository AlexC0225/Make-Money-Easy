import { useMemo, useRef, useState, useEffect } from 'react'
import { EquityChart } from '../strategies/timeline/EquityChart'
import { drawdown, number, pct, type Event } from '../strategies/timeline/timeline'
import '../strategies/timeline/timeline.css'
import { stages, type Report, type Trade } from './breakout'
import { money } from './ideaFeed'

export function TradeDetail({ item }: { item: Trade }) {
  return <div className="bo-fill">
    <p>訊號日 {item.signal_date} · 量比 {number(item.ratio)} 倍 · 開盤需高於 {money(item.floor)} 且不超過 {money(item.ceiling)}。</p>
    {item.status === 'skipped' && item.entry_check_date && item.opening != null && <p>{item.entry_check_date} 開盤 {money(item.opening)} 元</p>}
    {item.buy_date && <div className="bo-legs">
      <span>買進 <b>{item.buy_date}</b>&emsp;{number(item.buy_price ?? undefined)} 元 × {number(item.quantity)} 股</span>
      {item.sell_date && <span>賣出 <b>{item.sell_date}</b>&emsp;{number(item.sell_price ?? undefined)} 元</span>}
      {item.pnl != null && <span>{item.sell_date ? '淨損益' : '未實現'} <b>{number(item.pnl, 2, true)} 元</b>&emsp;{pct(item.return_rate)}</span>}
    </div>}
    <p>{item.exit_signal_date && '退出訊號 ' + item.exit_signal_date + ' · '}{item.reason}
      {!!item.exit_misses?.length && ' 有 ' + item.exit_misses.length + ' 次開盤未能賣出。'}</p>
  </div>
}

function tradeChart(report: Report, stockName: string) {
  const curve = report.curve
  const dates = new Map(curve.map((p, i) => [p.date, i]))
  const positions = report.trades.flatMap((t, id) => {
    if (!t.buy_date) return []
    const from = dates.get(t.buy_date)
    const to = t.sell_date ? dates.get(t.sell_date) : curve.length - 1
    if (from == null || to == null) return []
    return [{
      from, to, id, buy: { date: t.buy_date, stock_name: stockName, quantity: t.quantity },
      sell: t.sell_date ? { date: t.sell_date } : undefined,
    }]
  })
  const events: Event<typeof positions[number]>[] = []
  for (const position of positions) {
    events.push({ position, index: position.from, buy: true })
    if (position.sell) events.push({ position, index: position.to, buy: false })
  }
  return { curve, positions, events, draw: drawdown(curve, report.capital).draw }
}

export function BreakoutTrades({ report, name }: { report: Report; name: string }) {
  const chart = useMemo(() => tradeChart(report, name), [name, report])
  const [selected, select] = useState(chart.positions.at(-1)?.id ?? report.trades.length - 1)
  const trade = report.trades[selected]
  const container = useRef<HTMLDivElement>(null)
  const [width, measure] = useState(0)
  useEffect(() => {
    const observer = new ResizeObserver(([entry]) => measure(entry.contentRect.width))
    observer.observe(container.current!)
    return () => observer.disconnect()
  }, [])

  return <div className="bo-chart-wrap">
    <div className="bo-chart" ref={container}>
      <h3>淨值與回撤</h3>
      {width > 0 && chart.curve.length > 0 && report.total_return != null &&
        <EquityChart data={chart} current={chart.positions.find(p => p.id === selected)}
          label="" first={0} width={width} onSelect={p => select(p.id)} />}
    </div>
    {trade ? <div className="bo-selection">
      <label>逐筆訊號
        <select value={selected} onChange={e => select(Number(e.target.value))}>
          {report.trades.map((t, i) => <option value={i} key={t.signal_date}>
            {t.signal_date}&emsp;{stages[t.status]}{t.sell_date && t.pnl != null && ' · ' + number(t.pnl, 2, true) + ' 元'}
          </option>).reverse()}
        </select>
      </label>
      <TradeDetail item={trade} />
    </div> : <p>{report.total_return == null ? '可用日線不足，無法驗證。' : '這段期間沒有符合條件的訊號。'}</p>}
  </div>
}
