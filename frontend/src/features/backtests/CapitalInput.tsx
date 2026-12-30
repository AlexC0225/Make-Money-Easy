import { ScopePicker } from '../../workspace/ScopePicker'
import type { useCapital } from './capital'

export function CapitalInput({ budget, disabled }: { budget: ReturnType<typeof useCapital>; disabled?: boolean }) {
  return <div className="lab-budget">
    <div className="close-line"><strong>模擬起始資金</strong>
      {budget.local && !budget.custom && <ScopePicker disabled={disabled} />}</div>
    {budget.custom ? <label>自訂本金（{budget.currency}）
      <input type="number" aria-label="自訂本金" required min="0.01" step="any" disabled={disabled}
        value={budget.input} onChange={event => budget.setInput(event.target.value)} />
    </label> : <>
      <div className="budget-number">{budget.timestamp ? budget.amount.toLocaleString('zh-TW', { maximumFractionDigits: 2 }) : '—'}
        <small> {budget.currency}</small></div>
      {budget.timestamp && <small>試算表現金 · {new Date(budget.timestamp).toLocaleString('zh-TW', {
        timeZone: 'Asia/Taipei', hour12: false })} 同步 · 不含持股、不換匯</small>}
      {budget.stale && <small className="close-warn">快照已超過 48 小時，請核對後再使用。</small>}
    </>}
    {budget.problem && <small role="status" className="close-warn">{budget.problem}</small>}
    {budget.local && <button type="button" className="close-text" disabled={disabled} onClick={budget.toggle}>
      {budget.custom ? '改用帳戶現金' : '手動調整本金'}</button>}
  </div>
}
