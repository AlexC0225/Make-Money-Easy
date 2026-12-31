import type { BacktestRunPayload } from '../../api/contracts'

const PREFIX = 'mme-backtest-submissions:'

export function backtestSubmissionIntent(request: BacktestRunPayload): string {
  return 'submit:' + JSON.stringify({
    code: request.code,
    strategy_name: request.strategy_name,
    start_date: request.start_date,
    end_date: request.end_date,
    initial_cash: request.initial_cash,
    cash_scope: request.cash_scope,
    expected_cash: request.expected_cash,
    position_sizing_mode: request.position_sizing_mode,
    lot_size: request.lot_size,
    cash_allocation_pct: request.cash_allocation_pct,
    max_open_positions: request.max_open_positions,
    portfolio_mode: request.portfolio_mode ?? false,
    user_id: request.user_id,
    ...(request.source_candidate_batch_id ? { source_candidate_batch_id: request.source_candidate_batch_id } : {}),
  })
}

function readSubmissions(ownerId: number): Record<string, string> {
  const raw = window.sessionStorage.getItem(PREFIX + ownerId)
  if (!raw) return {}
  const parsed: unknown = JSON.parse(raw)
  if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) throw new Error('無法讀取待確認的回測提交識別。')
  return Object.fromEntries(Object.entries(parsed).filter(([, value]) => typeof value === 'string'))
}

export async function submitWithIdentity<T>(ownerId: number | null, intent: string, send: (key: string) => Promise<T>): Promise<T> {
  if (ownerId === null) throw new Error('請先登入再提交回測。')
  const submissions = readSubmissions(ownerId)
  const key = submissions[intent] ?? crypto.randomUUID()
  // Save before sending. A lost response or page reload must reuse this key.
  window.sessionStorage.setItem(PREFIX + ownerId, JSON.stringify({ ...submissions, [intent]: key }))
  return send(key)
}

export function startNewBacktestSubmission(ownerId: number | null, intent: string) {
  if (ownerId === null) return
  const submissions = readSubmissions(ownerId)
  delete submissions[intent]
  window.sessionStorage.setItem(PREFIX + ownerId, JSON.stringify(submissions))
}

export function clearBacktestSubmissions() {
  const keys = Object.keys(window.sessionStorage).filter((key) => key.startsWith(PREFIX))
  keys.forEach((key) => window.sessionStorage.removeItem(key))
}
