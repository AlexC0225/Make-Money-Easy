import type { BacktestResult } from '../../api/contracts'
import { formatCurrency, formatPercent } from '../../shared/format'
import { coverageRules } from '../market/coverage'

export function ResultBrief({ result }: { result: BacktestResult }) {
  const run = result.result
  const from = result.experiment?.request.cash_source
  const skipped = run.skipped_orders?.length ?? 0
  const target = result.is_portfolio ? `${result.portfolio_codes.length} 檔投組` : `${result.stock_code} ${result.stock_name}`
  const note = !run.trade_count
    ? skipped ? '有訊號但未成交，先檢查資金與行情限制。' : '這段期間沒有成交，無法評估進出效果。'
    : !run.closed_trade_count ? '尚無完整買賣，期末報酬包含持股市值。'
      : run.closed_trade_count < 10 ? '完整交易不到 10 筆，單筆結果影響較大。' : '結果只反映歷史期間，請一併檢查回撤與比較基準。'
  return <section className="lab-brief" aria-label="本次結果">
    <h3>{target} · {coverageRules[result.strategy_name] ?? result.strategy_name}</h3>
    <p>{result.start_date} 至 {result.end_date} · {from ? `${from.scope === 'both' ? '一起' : from.scope} 台幣現金` : '起始本金'} {formatCurrency(run.initial_cash)}
      {from && <> · {new Date(from.imported_at).toLocaleString('zh-TW', { timeZone: 'Asia/Taipei' })} 同步{from.stale && '（當時資料較舊）'}</>}</p>
    <dl>
      <div><dt>總報酬</dt><dd>{run.trade_count ? formatPercent(result.total_return) : '未成交'}</dd></div>
      <div><dt>最大回撤</dt><dd>{run.trade_count ? formatPercent(result.max_drawdown) : '—'}</dd></div>
      <div><dt>完整買賣</dt><dd>{run.closed_trade_count ?? 0} 筆</dd></div>
      <div><dt>期末資產</dt><dd>{formatCurrency(run.final_equity)}</dd></div>
    </dl>
    <p>{note}{skipped > 0 && ` 有 ${skipped} 筆未執行，詳見交易明細。`}</p>
  </section>
}
