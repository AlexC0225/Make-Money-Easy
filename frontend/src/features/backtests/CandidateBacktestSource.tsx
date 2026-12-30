import { Link } from 'react-router-dom'
import type { CandidateBacktestContext } from '../../api/contracts'
import { StrategyParameters } from './BacktestExperimentDetails'
import { CandidateSourceLink } from './CandidateSourceLink'

export function CandidateBacktestSource({ source }: { source: CandidateBacktestContext }) {
  return <section className="info-card" aria-label="候選回測條件">
    <h3>候選回測條件：{source.stock_code} {source.stock_name}</h3>
    {source.strategy ? <>
      <p>{source.strategy.title} · 策略版本 {source.strategy.version}</p>
      <p>分析情境：{source.strategy.analysis_context === 'after_close' ? '收盤分析' : '盤中訊號'}</p>
      <StrategyParameters parameters={source.strategy.parameters} />
    </> : null}
    <p>原精選保存行情：{source.available_start ?? '未知'} ～ {source.available_end ?? '未知'}（含暖機）。補齊資料不會改寫原始快照。</p>
    <p>候選產生時間：{new Date(source.generated_at).toLocaleString('zh-TW', { timeZone: 'Asia/Taipei', hour12: false })}（台灣時間）</p>
    <p>歷史交易依當時可用行情重新判斷，不把本次候選訊號套用到過去。</p>
    <details><summary>來源識別</summary><p>批次：{source.batch_id}</p><p>資料版本：{source.data_version ?? '未知'}</p></details>
    {source.unavailable_reason ? <p role="alert">{source.unavailable_reason}</p> : null}
    <div className="inline-actions">
      <CandidateSourceLink source={source} />
      <Link to="/backtests">另建一般回測</Link>
    </div>
  </section>
}
