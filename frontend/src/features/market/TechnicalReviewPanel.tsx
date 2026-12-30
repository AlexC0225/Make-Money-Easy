import { useState } from 'react'
import { Check, Minus } from 'lucide-react'
import { withResearchStrategy } from '../strategies/researchStrategy'
import { useSearchParams } from 'react-router-dom'
import { strategyReason } from '../strategies/strategyReasons'
import { price, sizePosition, type TechnicalReview } from './technicals'
import type { ResearchCondition, StrategyDefinition } from '../../api/contracts'
import { KLineChart } from './KLineChart'
import './technical-review.css'

function reading(value: number | boolean, unit: string) {
  if (typeof value === 'boolean') return value ? '成立' : '未成立'
  if (unit === '比例') return `${(value * 100).toFixed(2)}%`
  return value.toLocaleString('zh-TW', { maximumFractionDigits: 4 }) + (unit === '數值' ? '' : unit)
}

function Evidence({ conditions }: { conditions: ResearchCondition[] }) {
  return <div className="technical-evidence">
    <h4>進場條件 <span>{conditions.filter(item => item.passed).length} / {conditions.length}</span></h4>
    <ul>{conditions.map(item => <li key={item.key} className={item.passed ? 'met' : 'waiting'}>
      <span role="img" aria-label={item.passed ? '符合' : '未符合'}>{item.passed ? <Check size={15} /> : <Minus size={15} />}</span>
      <span>{item.label}</span>
      <strong>實際 {reading(item.value, item.unit)} · 須 {item.comparison} {reading(item.threshold, item.unit)}</strong>
    </li>)}</ul>
    <small>數字經過四捨五入，判斷採用原始精度。</small>
  </div>
}

function PositionSizer({ review }: { review: TechnicalReview }) {
  const { costs, entry } = review
  const [capital, setCapital] = useState('1000000')
  const [risk, setRisk] = useState('1')
  const [buy, setBuy] = useState(review.bars.at(-1)?.close_price?.toFixed(2) ?? '')
  const [sell, setSell] = useState(() => {
    const levels = [entry?.structure_level ?? 0, entry?.protective_stop ?? 0]
    const stop = Math.max(0, ...levels.filter(level => Number(level.toFixed(2)) < Number(buy)))
    return stop > 0 ? stop.toFixed(2) : ''
  })
  const result = sizePosition(Number(capital), Number(risk), Number(buy), Number(sell), costs)
  return <section className="technical-risk" aria-label="部位風險試算">
    <header><h4>部位風險試算</h4><span>做多 · 以股為單位</span></header>
    <p>從收盤價試算新部位。預設退出價取收盤下方的結構與保護價中較高者。修改進場價後請自行確認退出價，不會變更帳戶或下單。</p>
    <div className="technical-risk__inputs">
      <label>試算資金（元）<input type="number" min="0" step="any" value={capital} onChange={event => setCapital(event.target.value)} /></label>
      <label>單筆風險（%）<input type="number" min="0" max="100" step="any" value={risk} onChange={event => setRisk(event.target.value)} /></label>
      <label>預計進場價<input type="number" min="0" step="any" value={buy} onChange={event => setBuy(event.target.value)} /></label>
      <label>預計退出價<input type="number" min="0" step="any" value={sell} onChange={event => setSell(event.target.value)} placeholder="自行設定" /></label>
    </div>
    <div className="technical-risk__result" role="status" aria-label="試算結果">
      {!sell ? <span>輸入預計退出價後，即可試算部位。</span> : typeof result === 'string' ? <span>{result}</span> : <>
        <div>預算內股數<strong>{result.shares.toLocaleString('zh-TW')} 股</strong></div>
        <div>買入需備<strong>{price(result.required)} 元</strong></div>
        <div>試算損失 / 預算<strong>{price(result.loss)} / {price(result.budget)} 元</strong></div>
        <div>來回費稅<strong>{price(result.expenses)} 元</strong></div>
      </>}
    </div>
    <small>沿用模擬費率，雙邊手續費 {Number((costs.fee_rate * 100).toFixed(5))}%（每筆至少 {costs.minimum_fee} 元），賣出稅 {Number((costs.tax_rate * 100).toFixed(5))}%。假設按輸入價格成交，未含滑價。跳空、延遲或無法成交可能使損失超過預算。</small>
  </section>
}

type Props = {
  review?: TechnicalReview
  strategies: StrategyDefinition[]
  strategy: string
  code: string
  error?: string
}

export function TechnicalReviewPanel({ review, strategies, strategy, code, error }: Props) {
  const [params, setParams] = useSearchParams()
  const entry = review?.entry
  const holding = review?.holding
  const assessment = holding?.signal === 'BLOCKED' ? entry : holding ?? entry
  const last = review?.bars.at(-1)
  const previous = review?.bars.at(-2)?.close_price
  const change = previous && last?.close_price != null ? (last.close_price / previous - 1) * 100 : null
  function updateStrategy(value: string) {
    const next = withResearchStrategy(params, value)
    next.set('symbol', code)
    next.delete('candidate_context')
    setParams(next)
  }
  return <section className="technical-review" aria-label="日線技術分析">
    <header className="technical-review__header">
      <div>
        <span>{review?.historical ? '歷史檢視' : '日線分析'} · {last?.trade_date ?? ''} · {review?.code ?? code} {review?.name}</span>
        <h3>{price(last?.close_price)} {change != null && <small className={change > 0 ? 'rise' : 'fall'}>{change > 0 ? '+' : ''}{change.toFixed(2)}%</small>}</h3>
      </div>
      <label>技術分析策略<select value={strategy} onChange={event => updateStrategy(event.target.value)}>
        {strategies.map(item => <option key={item.name} value={item.name}>{item.title}</option>)}
      </select></label>
    </header>
    {error ? <p role="alert">{error}</p> : !review ? <p role="status">正在讀取日線與策略條件…</p> : <>
      {params.has('candidate_batch') && <p className="technical-note">圖表依所選日期與目前儲存行情重算。原批次證據可在下方對照，切換策略會離開原批次。</p>}
      {review.historical && <p className="technical-note">歷史分析不套用今天的持倉，也不代表目前仍有相同訊號。</p>}
      {!review.readiness.ready && <p className="technical-note" role="status">{review.readiness.reason} 暫停進出場判斷。可將結束日期設為已完整同步的交易日，查看歷史條件。</p>}
      {review.analysis_error && <p role="alert">{review.analysis_error}</p>}
      {entry && <div className={`technical-review__summary signal-${entry.signal}`}>
        <strong>{entry.signal === 'BUY' ? '符合進場條件' : entry.signal === 'SELL' ? '出現賣出訊號' : '等待進場條件'}</strong>
        <span>{strategyReason(entry.reason)}</span>
        <span>收盤判斷 · v{review.version}</span>
      </div>}
      {!review.qualification.eligible && review.readiness.ready && <p className="technical-note">未通過精選資格。{review.qualification.reason}</p>}
      {review.bars.length > 0 ? <KLineChart review={review} /> : <p>這個區間沒有已儲存的日線。</p>}
      {entry && assessment && <div className="technical-review__details">
        <Evidence conditions={entry.conditions} />
        <div className="technical-review__thesis">
          <h4>{holding ? '以此策略檢查我的持倉' : '進場後如何追蹤'}</h4>
          {holding && <div className="technical-holding">
            {review.holding_strategy?.source === 'entry' && <p>模擬出場{review.holding_strategy.note}</p>}
            {review.holding_strategy?.source === 'plan' && <p>無法確認進場策略，模擬出場會依生效計畫評估。</p>}
            <strong>{holding.signal === 'BLOCKED' ? '未完成持倉評估' : holding.signal === 'SELL' ? '退出條件已觸發' : '尚未觸發退出'}</strong>
            <p>{holding.quantity.toLocaleString('zh-TW')} 股 · 進場參考價 {price(holding.entry_price)} · {holding.entry_date ?? '進場日未知'}</p>
            <p>{strategyReason(holding.reason)}</p>
            {holding.signal !== 'BLOCKED' && holding.entry_date == null && <p>無法還原原始進場結構或完整持有日數。</p>}
            <small>只依上方選擇的策略試算，未變更模擬計畫。</small>
          </div>}
          <h5>{holding?.signal === 'BLOCKED' ? '一般持有條件' : '持有理由'}</h5><p>{assessment.hold_reason}</p>
          <h5>退出條件</h5><p>{assessment.exit_rule}</p>
          <div className="technical-review__metrics">
            {assessment.atr14 != null && <span>ATR(14) {price(assessment.atr14)}</span>}
            {holding && holding.signal !== 'BLOCKED' && holding.protection_atr != null && <span>進場訊號日 ATR {price(holding.protection_atr)}</span>}
            {assessment.rsi2 != null && <span>RSI(2) {price(assessment.rsi2)}</span>}
            {assessment.rsi14 != null && <span>RSI(14) {price(assessment.rsi14)}</span>}
            {assessment.max_holding_days != null && <span>既有策略期限 {assessment.max_holding_days} 個交易日</span>}
            {holding?.entry_date && holding.signal !== 'BLOCKED' && holding.holding_days != null && <span>已持有 {holding.holding_days} 個交易日</span>}
          </div>
          <small>以日線收盤確認。盤中報價僅供觀察，成交時間與價格另依執行規則決定。</small>
        </div>
      </div>}
      {entry && <PositionSizer key={`${review.strategy}:${last?.trade_date}:${last?.close_price}`} review={review} />}
      <small>資料為已儲存日線，價格調整方式尚未確認。除權息與行情修訂可能改變指標。</small>
    </>}
  </section>
}
