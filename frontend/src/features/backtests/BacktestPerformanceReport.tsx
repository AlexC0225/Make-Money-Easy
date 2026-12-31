import { memo } from 'react'
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'

import type { BacktestResult, BacktestPerformance, PerformanceMetric } from '../../api/contracts'
import { formatCurrency, formatPercent } from '../../shared/format'

const statusLabels: Record<PerformanceMetric['status'], string> = {
  ok: '可計算', no_trades: '無交易', no_closed_trades: '尚無平倉交易',
  no_losses: '無虧損交易，無有限比值', insufficient_sample: '樣本不足', zero_variance: '報酬無變動，無法計算',
}
const metricLabels: Record<keyof BacktestPerformance['metrics'], string> = {
  total_return: '總報酬', max_drawdown: '最大回撤', win_rate: '勝率', profit_factor: 'Profit Factor', sharpe_ratio: 'Sharpe',
}

export const BacktestPerformanceReport = memo(function BacktestPerformanceReport({ result }: { result: BacktestResult }) {
  const report = result.result.performance
  if (!report) {
    return <section aria-label="績效報告" className="info-card">
      <p>舊版績效定義與計算狀態未知；成本、回撤及損益拆分未記錄，不以零代替。</p>
      <p>原紀錄總報酬 {formatPercent(result.total_return)}；原紀錄最大回撤 {formatPercent(result.max_drawdown)}。</p>
      <p>期末權益 {formatCurrency(result.result.final_equity)}</p>
    </section>
  }
  const points = report.drawdown_curve.map((point) => ({ ...point, label: point.phase === 'initial' ? `${point.date} 起始` : point.date }))
  return <section aria-label="績效報告" className="stack-form">
    <div className="metric-grid">
      {(Object.keys(metricLabels) as Array<keyof typeof metricLabels>).map((key) => {
        const metric = report.metrics[key]
        return <article className="metric-card" key={key}>
          <span>{metricLabels[key]}</span>
          <strong>{metric.value === null ? statusLabels[metric.status] :
            key === 'profit_factor' || key === 'sharpe_ratio' ? metric.value.toFixed(2) : formatPercent(metric.value)}</strong>
        </article>
      })}
    </div>
    <div className="setup-summary-grid">
      {([
        ['期末權益', formatCurrency(result.result.final_equity)],
        ['已實現損益', formatCurrency(report.realized_pnl)],
        ['未實現損益', formatCurrency(report.unrealized_pnl)],
        ['交易成本合計', formatCurrency(report.costs.total)],
        ['已平倉次數', report.closed_trade_count],
        ['未平倉檔數', report.open_positions.length],
      ] as const).map(([label, value]) => <article className="setup-summary-card" key={label}>
        <span>{label}</span><strong>{value}</strong>
      </article>)}
    </div>
    <p>手續費 {formatCurrency(report.costs.fees)}；交易稅 {formatCurrency(report.costs.taxes)}。日報酬樣本 {report.return_sample_count} 筆。</p>
    <strong>回撤曲線</strong>
    <ResponsiveContainer width="100%" height={200}>
      <LineChart data={points} margin={{ top: 10, right: 15, bottom: 5, left: 0 }}>
        <CartesianGrid stroke="var(--line,#ccc)" strokeDasharray="4 4" />
        <XAxis dataKey="label" tick={{ fontSize: 12 }} minTickGap={24} />
        <YAxis width="auto" tick={{ fontSize: 12 }} tickFormatter={(value: number) => formatPercent(value)} domain={[0, 'auto']} />
        <Tooltip contentStyle={{ background: 'var(--panel,white)', borderColor: 'var(--line2,#ccc)' }} formatter={(value) => [formatPercent(Number(value)), '回撤']} />
        <Line isAnimationActive={false} type="linear" dataKey="drawdown" name="回撤" stroke="var(--alert,#b34636)" dot={false} />
      </LineChart>
    </ResponsiveContainer>
    {report.open_positions.length > 0 ? <div className="table-wrap"><table className="data-table">
      <thead><tr><th>未平倉股票</th><th>股數</th><th>含費成本</th><th>期末市值</th><th>未實現損益</th></tr></thead>
      <tbody>{report.open_positions.map((position) => <tr key={position.stock_code}>
        <td>{position.stock_code} {position.stock_name}</td><td>{position.quantity}</td>
        <td>{formatCurrency(position.entry_cost)}</td><td>{formatCurrency(position.market_value)}</td>
        <td>{formatCurrency(position.unrealized_pnl)}</td>
      </tr>)}</tbody>
    </table></div> : <p>期末沒有未平倉部位。</p>}
    <details><summary>指標定義 v{report.version}</summary>
      {(Object.keys(metricLabels) as Array<keyof typeof metricLabels>).map((key) => <p key={key}>
        {metricLabels[key]}：{report.definitions[key]}
      </p>)}
      {report.notes.map((note) => <p key={note}>{note}</p>)}
    </details>
  </section>
})
