import { useQuery } from '@tanstack/react-query'
import { Link, useSearchParams } from 'react-router-dom'
import { api } from '../../api'
import { BacktestBenchmark } from './BacktestBenchmark'
import { StrategyParameters } from './BacktestExperimentDetails'
import { ExecutionPolicyDetails } from './ExecutionPolicyDetails'
import { QueryStatus } from '../../shared/ui/QueryStatus'
import { getActiveUserId } from '../../shared/storage'
import { formatCurrency } from '../../shared/format'
import './BacktestLayout.css'

const statusLabels = { compatible: '保存條件相容，可並列研究', different: '條件不同，請先檢視差異', unknown: '比較資訊不足，不能判定相容' }

export function BacktestComparisonPage() {
  const [search] = useSearchParams()
  const ids = (search.get('ids') ?? '').split(',').map(Number)
  const valid = ids.length >= 2 && ids.length <= 4 && new Set(ids).size === ids.length && ids.every((id) => Number.isSafeInteger(id) && id > 0)
  const comparison = useQuery({ queryKey: ['backtest-comparison', getActiveUserId(), ids],
    queryFn: () => api.compareBacktests(ids), enabled: valid, retry: false })
  const data = comparison.data
  return <div className="page-grid backtest-comparison">
    <section className="hero-strip"><div><h2>回測比較</h2><Link to="/backtests#history">返回回測紀錄</Link></div></section>
    {!valid ? <p role="alert">請從紀錄選擇 2 至 4 筆不同回測。</p> : <QueryStatus query={comparison} label="回測比較" />}
    {data ? <>
      <p role="status">{statusLabels[data.compatibility.status]}</p><p>{data.compatibility.notice}</p>
      {data.compatibility.differences.length ? <section aria-label="比較差異" className="info-card">
        <h3>比較差異</h3><ul>{data.compatibility.differences.map((difference) => <li key={difference.field}>
          {difference.label}：{difference.reason === 'unknown' ? '至少一筆缺少完整保存資訊' : '保存條件不同'}，請參照下方各次紀錄。
        </li>)}</ul>
      </section> : null}
      <div className="table-wrap bt-matrix"><table className="data-table" aria-label="保存的比較條件">
        <thead><tr><th>條件</th>{data.results.map((result) => <th key={result.id}><Link to={`/backtests/${result.id}`}>回測 #{result.id}</Link></th>)}</tr></thead>
        <tbody>
          <tr><th>初始資金</th>{data.results.map((result) => <td key={result.id}>{result.experiment ? formatCurrency(result.experiment.request.initial_cash) : '未知'}</td>)}</tr>
          <tr><th>股票池與配置順序</th>{data.results.map((result) => <td key={result.id}>{result.experiment?.request.codes.join('、') ?? '未知'}</td>)}</tr>
          <tr><th>要求區間</th>{data.results.map((result) => <td key={result.id}>{result.start_date} ～ {result.end_date}</td>)}</tr>
          <tr><th>各股有效區間</th>{data.results.map((result) => <td key={result.id}>{result.result.effective_ranges?.map((row) => <p key={row.code}>{row.code}：{row.effective_start ?? '未知'} ～ {row.effective_end ?? '未知'}</p>) ?? '未知'}</td>)}</tr>
          <tr><th>策略版本與參數</th>{data.results.map((result) => <td key={result.id}>{result.experiment ? <>
            <p>{result.experiment.strategy.title} · v{result.experiment.strategy.version}</p>
            <StrategyParameters parameters={result.experiment.strategy.parameters} />
          </> : `${result.strategy_name} · 版本未知`}</td>)}</tr>
          <tr><th>分析情境</th>{data.results.map((result) => <td key={result.id}>{result.experiment?.strategy.analysis_context === 'after_close' ? '收盤分析' : result.experiment?.strategy.analysis_context === 'intraday' ? '盤中訊號' : '未知'}</td>)}</tr>
          <tr><th>資料版本</th>{data.results.map((result) => <td key={result.id} style={{ overflowWrap: 'anywhere' }}>{result.data_version ?? '未知'}</td>)}</tr>
          <tr><th>引擎版本</th>{data.results.map((result) => <td key={result.id} style={{ overflowWrap: 'anywhere' }}>{result.engine_version ?? '未知'}</td>)}</tr>
          <tr><th>成本與成交政策</th>{data.results.map((result) => <td key={result.id}>
            <p>{result.result.execution_policy?.label ?? '未知'}</p>
            <p>手續費率：{result.result.execution_policy?.fee_rate == null ? '未知' : `${(result.result.execution_policy.fee_rate * 100).toFixed(4)}%`}</p>
            <p>交易稅率：{result.result.execution_policy?.tax_rate == null ? '未知' : `${(result.result.execution_policy.tax_rate * 100).toFixed(4)}%`}</p>
            <details><summary>完整成交政策</summary><ExecutionPolicyDetails result={result} /></details>
          </td>)}</tr>
        </tbody>
      </table></div>
      {data.results.map((result) => <BacktestBenchmark key={result.id} result={result} />)}
    </> : null}
  </div>
}
