import type { PositionAssessment } from '../../api/contracts'
import { strategyReason } from '../strategies/strategyReasons'

const signalLabels: Record<string, string> = { BUY: '買入', SELL: '賣出', HOLD: '持有' }
const executionLabels: Record<string, string> = {
  APPLIED: '已成交', REJECTED: '已拒絕', BLOCKED: '已阻擋', FAILED: '失敗', SKIPPED: '已略過',
}

export function HoldingAssessment({ assessment }: { assessment: (PositionAssessment & { strategy_note?: string | null }) | null }) {
  if (!assessment) return <span>尚未執行持倉評估</span>
  return <div>
    <strong>{assessment.status === 'unevaluated' ? '未完成評估' : `已評估：${signalLabels[assessment.signal ?? ''] ?? assessment.signal}`}</strong>
    <p>{new Date(assessment.checked_at).toLocaleString('zh-TW', { timeZone: 'Asia/Taipei', hour12: false })}</p>
    <p>台灣時間 · {assessment.strategy_name}</p>
    {assessment.strategy_note && assessment.strategy_note !== assessment.reason && <p>{assessment.strategy_note}</p>}
    <p>{strategyReason(assessment.reason)}</p>
    <p>執行：{executionLabels[assessment.execution_status] ?? assessment.execution_status}，{assessment.execution_message}</p>
  </div>
}
