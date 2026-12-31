import { request } from './client'
import type { CashSource } from './contracts'

const path = '/strategy-validation'

export type ValidationOption = {
  name: string
  title: string
  version: string
  description: string
  minimum_history: number
}

export type ValidationPlan = {
  strategy_name: string
  codes: string[]
  use_exclusions: boolean
  start_date: string
  split_date: string | null
  end_date: string
  initial_cash?: number
  cash_scope?: CashSource['scope']
  expected_cash?: number
  max_open_positions: number
  cash_allocation_pct: number
  slippage_bps: number
}

type ValidationDay = {
  date: string
  observed: number
  ready: number
  liquid: number
  candidates: number
  holdings: number
  exits: string[]
  unchecked_holdings: string[]
  selected: Array<{
    code: string
    rank: number
    score: number
    blocked: 'holding' | 'excluded' | null
    components: Array<{ label: string, value: number, comparison: string, threshold: number, points: number }>
  }>
}

export type ReplayBar = { date: string, open: number, high: number, low: number, close: number, lines: number[] }
export type ReplayBars = Record<string, ReplayBar[]>
export type MarketIndex = '0050' | 'TAIEX'
export type MarketSeries = { source: string, note: string, values: number[] | null, unavailable?: string }

export type ValidationSample = {
  label: string
  start: string
  end: string
  days: ValidationDay[]
  first_ready: string | null
  ready_days: number
  signal_days: number
  coverage_gaps: Array<{ code: string, days: number }>
  missing_codes: number
  performance: {
    metrics: Record<string, { value: number | null }>
    costs: { fees: number, taxes: number, total: number }
    closed_trade_count: number
    realized_pnl: number
    unrealized_pnl: number
    open_positions: Array<{ stock_code: string, stock_name: string, quantity: number, unrealized_pnl: number,
      entry_cost: number, market_price: number, market_value: number }>
  } | null
  benchmark: {
    total_return: number | null, max_drawdown: number | null, invested_count: number, fees_and_tax: number, slippage: number
    remaining_cash?: number, unaffordable_count?: number, volume_conflicts?: number
  }
  volume_conflicts?: number
  slippage: number
  exit_reasons: Record<string, { count: number, pnl: number }>
  average_pnl: number | null
  curve: Array<{ date: string, phase: string, equity: number, benchmark: number }>
  trades: Array<{
    stock_code: string, stock_name: string, side: 'BUY' | 'SELL', date: string, signal_date: string, quantity: number,
    price: number, fill_price?: number, fee: number, tax: number, slippage?: number, reason: string, pnl?: number
    conflicting_day_volume?: number
  }>
  skipped_orders: Array<{
    date: string, stock_code: string, stock_name: string, side: 'BUY' | 'SELL', reason: string, reason_code: string
    available_cash?: number
  }>
  replay?: ReplayBars
}

export type ValidationReport = {
  captured_at: string
  samples: ValidationSample[]
  execution_policy: { fee_rate: number, tax_rate: number, minimum_fee: number, comparison_note: string, limitations: string[] }
  minimum_history: number
  shortlist_limit: number
  turnover_days: number
  minimum_turnover: number
  universe: { count: number, notice: string }
  ranking: { formula: string, notice: string }
}

export type ValidationJob = {
  id: string
  validation_current?: boolean
  stock_names?: Record<string, string>
  created_at: string
  status: 'queued' | 'running' | 'failed' | 'succeeded'
  progress: string
  request: Omit<ValidationPlan, 'cash_scope' | 'expected_cash'> & {
    initial_cash: number
    cash_source?: CashSource
    strategy_title: string
    strategy_version: string
    universe: string[]
    exclusions: string[]
  }
}

export const validationApi = {
  options: () => request<ValidationOption[]>(path + '/options'),
  recent: () => request<ValidationJob[]>(path),
  detail: (id: string) => request<ValidationJob & { result: ValidationReport | null }>(path + '/' + encodeURIComponent(id)),
  reference: (id: string, sample: number, symbol: MarketIndex) =>
    request<MarketSeries>(path + '/' + encodeURIComponent(id) + '/reference', { params: { sample, symbol } }),
  replay: (id: string, sample: number) =>
    request<ReplayBars>(path + '/' + encodeURIComponent(id) + '/replay', { params: { sample } }),
  submit: (plan: ValidationPlan) => request<ValidationJob>(path, { method: 'POST', body: JSON.stringify(plan) }),
}
