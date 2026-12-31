import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'

import { request } from '../../api/client'
import type { BacktestResult } from '../../api/contracts'
import type { MarketIndex, MarketSeries } from '../../api/strategyValidation'
import { formatPercent } from '../../shared/format'
import { BacktestEquityChart } from './BacktestEquityChart'

type Choice = MarketIndex | 'hold' | 'off'

function difference(strategy: number, baseline: number) {
  const points = (strategy - baseline) * 100
  return Math.abs(points) < 0.005 ? '持平' : `${points > 0 ? '領先' : '落後'} ${Math.abs(points).toFixed(2)} 個百分點`
}

export function BacktestMarketChart({ result, ownerId }: { result: BacktestResult; ownerId: number | null }) {
  const [choice, setChoice] = useState<Choice>('0050')
  const run = result.result
  const hold = run.benchmark
  const holdName = result.is_portfolio ? '等額持有' : `持有 ${result.stock_code}`
  const market = choice === '0050' || choice === 'TAIEX'
  const name = choice === 'hold' ? holdName : choice === 'TAIEX' ? '加權指數' : '0050'
  const query = useQuery({
    queryKey: ['backtest-reference', ownerId, result.id, choice],
    queryFn: () => request<MarketSeries>(`/backtests/${result.id}/reference`, { params: { symbol: choice } }),
    enabled: market, retry: false, staleTime: 300_000,
  })
  const sessions = run.equity_curve.filter(point => point.phase === 'close')
  const values = query.data?.values
  const closes = new Map<string, number>()
  if (market && values && values.length === sessions.length) {
    sessions.forEach((point, index) => closes.set(point.date, values[index]))
  } else if (choice === 'hold' && hold?.trades.length) {
    for (const point of hold.equity_curve) {
      if (point.phase === 'close') closes.set(point.date, point.equity)
    }
  }
  const ready = sessions.length > 0 && sessions.every(point => Number.isFinite(closes.get(point.date)))
  const comparison = ready ? { name, closes, initial: run.initial_cash } : undefined
  const last = ready ? closes.get(sessions[sessions.length - 1].date) : undefined
  const baseline = last == null ? undefined : last / run.initial_cash - 1
  const source = market ? query.data?.source : '回測保存的持有基準'
  const note = market ? query.data?.note : '相同本金於期初開盤買入，計入交易成本，未動用的資金保留現金。'

  return <section aria-label="資產走勢與市場比較">
    <div className="close-line">
      <div>
        <h3>資產走勢</h3>
        {comparison && <small>{sessions[0].date} 至 {sessions[sessions.length - 1].date}</small>}
      </div>
      <label className="close-line">比較基準
        <select value={choice} onChange={event => setChoice(event.target.value as Choice)}>
          <option value="0050">0050</option>
          <option value="TAIEX">加權指數</option>
          {hold && <option value="hold">{holdName}</option>}
          <option value="off">關閉比較</option>
        </select>
      </label>
    </div>
    <BacktestEquityChart compact equityCurve={run.equity_curve} trades={run.trades} comparison={comparison} />
    {choice !== 'off' && <div role="status">
      {baseline != null ? <>
        <p>{run.trade_count > 0
          ? <>全期策略 {formatPercent(result.total_return)} · {name} {formatPercent(baseline)} · <strong>{difference(result.total_return, baseline)}</strong></>
          : <>本期策略未成交 · {name} {formatPercent(baseline)}</>}</p>
        <small>{source} · {note}</small>
      </> : market && query.isFetching ? <p>讀取{name}行情中…</p>
        : market ? <p>{source ?? name} · {query.data?.unavailable ?? '無法取得完整的比較行情。'}{' '}
          <button type="button" className="close-text" onClick={() => void query.refetch()}>重試比較</button>
        </p> : <p>原持有基準未成交或缺少完整估值。</p>}
    </div>}
  </section>
}
