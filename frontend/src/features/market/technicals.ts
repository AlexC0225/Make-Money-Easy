import { api } from '../../api'
import { isApiError, request } from '../../api/client'
import type { DailyDataReadiness, HistoricalPrice, ResearchCondition } from '../../api/contracts'

export type TechnicalBar = Omit<HistoricalPrice, 'turnover' | 'transaction_count'> & {
  ma5: number | null
  ma10: number | null
  ma20: number | null
  ma60: number | null
  ma120: number | null
  ma200: number | null
  volume_ma20: number | null
}

type Assessment = {
  signal: 'BUY' | 'SELL' | 'HOLD'
  reason: string
  conditions: ResearchCondition[]
  trigger: number | null
  trigger_label: string
  structure_level: number | null
  structure_label: string
  exit_condition: ResearchCondition
  holding_signal: 'HOLD' | 'SELL'
  hold_reason: string
  exit_rule: string
}

export type TechnicalReview = {
  code: string
  name: string
  strategy: string
  title: string
  version: string
  bars: TechnicalBar[]
  entry: Assessment | null
  holding_strategy: { source: 'entry' | 'blocked' | 'plan'; strategy_name: string; version: string; note: string } | null
  holding: ((Assessment | {
    signal: 'BLOCKED'; reason: string; structure_level: null; structure_label?: undefined
  }) & { entry_price: number; quantity: number; entry_date: string | null }) | null
  qualification: { eligible: boolean; reason: string }
  readiness: DailyDataReadiness
  historical: boolean
  analysis_error: string | null
  costs: { fee_rate: number; tax_rate: number; minimum_fee: number }
}

export async function getTechnicals(code: string, strategy: string, start: string, end: string) {
  const query = () => request<TechnicalReview>(`/technicals/${encodeURIComponent(code)}`, {
    params: { strategy_name: strategy, start_date: start || undefined, end_date: end || undefined },
  })
  // Preserve lookup of an unsynced ticker, but never overwrite stored evidence
  // merely because part of the visible chart includes a non-trading day.
  const initial = await query().catch((error: unknown) => {
    if (isApiError(error) && error.status === 404) return null
    throw error
  })
  if (initial?.bars.length) return initial
  const last = end || new Date().toLocaleDateString('sv-SE', { timeZone: 'Asia/Taipei' })
  const first = start || `${Number(last.slice(0, 4)) - 1}-${last.slice(5, 7)}-01`
  if (first > last && initial) return initial
  await api.getHistoryRange(code, first, last)
  return query()
}

export function price(value?: number | null) {
  return value == null ? '—' : value.toLocaleString('zh-TW', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

// Momentum compares two historical closes. Its threshold cannot be applied to today's price.
export function currentPriceLevel(strategy: string, level?: number | null) {
  return strategy === 'momentum_12_1' ? null : level
}

// Use the same per-fill rounding as app/utils/fees.py. Both the cash cap and
// round-trip loss increase monotonically with quantity.
export function sizePosition(capital: number, pct: number, entry: number, exit: number, costs: TechnicalReview['costs']) {
  if (![capital, pct, entry, exit].every((value) => Number.isFinite(value) && value > 0) || pct > 100) {
    return '資金和價位須大於零，單筆風險須介於 0% 與 100%（含）之間。'
  }
  if (exit >= entry) return '做多試算的退出價須低於進場價。'
  const budget = capital * (pct / 100)
  const fee = (amount: number) => Math.max(costs.minimum_fee, Math.floor(amount * costs.fee_rate))
  function totals(shares: number) {
    const buy = shares * entry
    const sell = shares * exit
    const expenses = fee(buy) + fee(sell) + Math.floor(sell * costs.tax_rate)
    return { shares, budget, expenses, required: buy + fee(buy), loss: buy - sell + expenses }
  }
  let low = 0
  let high = Math.floor(capital / entry)
  if (!Number.isSafeInteger(high)) return '輸入超出可試算範圍。'
  while (low < high) {
    const mid = low + Math.ceil((high - low) / 2)
    const { required, loss } = totals(mid)
    if (required <= capital && loss <= budget) low = mid
    else high = mid - 1
  }
  return low ? totals(low) : '資金或風險預算不足以負擔 1 股及費稅。'
}
