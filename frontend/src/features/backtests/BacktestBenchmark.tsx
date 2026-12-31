import { memo } from 'react'
import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import type { BacktestResult } from '../../api/contracts'
import { formatCurrency, formatPercent } from '../../shared/format'

export const BacktestBenchmark = memo(function BacktestBenchmark({ result }: { result: BacktestResult }) {
  const benchmark = result.result.benchmark
  const performance = result.result.performance
  const rowKey = (point: { date: string; phase?: string }) => `${point.date}:${point.phase ?? 'close'}`
  const benchmarkEquity = new Map(benchmark?.equity_curve.map((point) => [rowKey(point), point.equity]))
  const benchmarkDrawdown = new Map(benchmark?.performance.drawdown_curve.map((point) => [rowKey(point), point.drawdown]))
  const strategyDrawdown = new Map(performance?.drawdown_curve.map((point) => [rowKey(point), point.drawdown]))
  const points = result.result.equity_curve.map((point) => ({
    label: point.phase === 'initial' ? `${point.date} 起始` : point.date,
    strategyEquity: point.equity, benchmarkEquity: benchmarkEquity.get(rowKey(point)),
    strategyDrawdown: strategyDrawdown.get(rowKey(point)), benchmarkDrawdown: benchmarkDrawdown.get(rowKey(point)),
  }))
  const percent = (value: number | null | undefined) => value == null ? '未記錄' : formatPercent(value)
  const money = (value: number | undefined) => value == null ? '未記錄' : formatCurrency(value)
  const rows = [
    ['總報酬', percent(performance ? performance.metrics.total_return.value : result.total_return), percent(benchmark?.performance.metrics.total_return.value)],
    ['最大回撤', percent(performance ? performance.metrics.max_drawdown.value : result.max_drawdown), percent(benchmark?.performance.metrics.max_drawdown.value)],
    ['期末淨值', money(result.result.final_equity), money(benchmark?.final_equity)],
    ['剩餘現金', money(result.result.final_cash), money(benchmark?.final_cash)],
    ['手續費', money(performance?.costs.fees), money(benchmark?.performance.costs.fees)],
    ['交易稅', money(performance?.costs.taxes), money(benchmark?.performance.costs.taxes)],
  ]
  return <section className="info-card" aria-label={`回測 #${result.id} 的策略與持有基準`}>
    <h3>回測 #{result.id} · 策略與持有基準</h3>
    {benchmark ? <>
      <strong>{benchmark.policy.label} · v{benchmark.policy.version}</strong>
      <p>{benchmark.policy.notice}</p>
      <p>期初配置日：{benchmark.policy.entry_date}；每檔預算含費用 {money(benchmark.policy.allocation_per_stock)}。</p>
    </> : <p>持有基準未保存，不以目前行情補算或當成零報酬；保留策略原始績效。</p>}
    {!performance ? <p>舊版績效定義未知；總報酬與最大回撤保留原紀錄數值，缺少的成本與曲線標為未記錄。</p> : null}
    <div className="table-wrap"><table className="data-table" aria-label="策略與基準績效">
      <thead><tr><th>指標</th><th>策略</th><th>持有基準</th></tr></thead>
      <tbody>{rows.map(([label, strategy, baseline]) => <tr key={label}><th>{label}</th><td>{strategy}</td><td>{baseline}</td></tr>)}</tbody>
    </table></div>
    {(['Equity', 'Drawdown'] as const).map((kind) => <div key={kind}>
      <h4>{kind === 'Equity' ? '淨值曲線' : '回撤曲線'}</h4>
      {points.length === 0 || (kind === 'Drawdown' && !performance && !benchmark) ? <p>此曲線未記錄。</p> : <ResponsiveContainer width="100%" height={220}>
        <LineChart data={points} margin={{ top: 10, right: 20, bottom: 5, left: 10 }}>
          <CartesianGrid stroke="var(--line,#ccc)" strokeDasharray="4 4" /><XAxis dataKey="label" tick={{ fontSize: 12 }} minTickGap={24} />
          <YAxis width="auto" tick={{ fontSize: 12 }} tickFormatter={kind === 'Equity' ? formatCurrency : formatPercent} />
          <Tooltip contentStyle={{ background: 'var(--panel,white)', borderColor: 'var(--line2,#ccc)' }} formatter={(value) => kind === 'Equity' ? formatCurrency(Number(value)) : formatPercent(Number(value))} />
          <Legend />{kind === 'Equity' || performance ? <Line isAnimationActive={false} type="linear" dataKey={`strategy${kind}`} name="策略" stroke="var(--accent,#296b69)" dot={false} /> : null}
          {benchmark ? <Line isAnimationActive={false} type="linear" dataKey={`benchmark${kind}`} name="持有基準" stroke="var(--u,#a3662d)" dot={false} /> : null}
        </LineChart>
      </ResponsiveContainer>}
    </div>)}
    {benchmark ? <details><summary>保存的基準政策與未成交配置</summary>
      {benchmark.policy.rules.map((rule) => <p key={rule}>{rule}</p>)}
      <p>資料版本：{benchmark.data_version}</p>
      {benchmark.skipped_orders.length ? benchmark.skipped_orders.map((order, index) =>
        <p key={index}>{order.date} · {order.stock_code}：{order.reason}</p>) : <p>期初各檔配置皆已成交。</p>}
    </details> : null}
  </section>
})
