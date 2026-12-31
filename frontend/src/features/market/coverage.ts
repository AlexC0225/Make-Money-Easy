import { useQuery } from '@tanstack/react-query'
import { request } from '../../api/client'

export const coverageRules: Record<string, string> = {
  donchian_20_10: '唐奇安通道突破',
  sma200_trend: '200 日均線趨勢',
  momentum_12_1: '12−1 個月動能',
}

type RuleCondition = { key: string; label: string; value: number; comparison: string; threshold: number; unit: string; passed: boolean }

export type CoverageSignal = {
  signal: 'BUY' | 'HOLD'
  holding_signal: 'SELL' | 'HOLD'
  reason: string
  conditions: RuleCondition[]
  exit_condition: RuleCondition
  metric_label: string
  trigger: number
  trigger_label: string
  structure_level: number
  structure_label: string
  hold_reason: string
  exit_rule: string
}

export type CoverageStock = {
  code: string
  name: string
  industry: string
  market: string
  instrument_type: string
  listed: boolean
  is_active: boolean
  history_days: number
  first_date: string | null
  latest_date: string | null
  current: boolean
  close: number | null
  change_pct: number | null
  turnover: number | null
  valid_days: number
  eligible: boolean
  strategies: string[]
  reason: string
  liquid_days: number
  selection_eligible: boolean
  selection_strategies: string[]
  selection_reason: string
  matched_strategies: string[]
  ranks: Record<string, number>
  signals: Record<string, CoverageSignal>
}

type CoverageSummary = {
  total: number
  collected: number
  listed: number
  current: number
  eligible: number
  selection_eligible: number
  matched: number
  strategy_counts: Record<string, number>
  selection_counts: Record<string, number>
  matched_counts: Record<string, number>
  compared: number
  up: number
  flat: number
  down: number
  median_return: number | null
  turnover: number | null
}

export type Coverage = CoverageSummary & {
  expected: string | null
  as_of: string | null
  previous: string | null
  strategy_requirements: Record<string, number>
  industries: (CoverageSummary & { industry: string })[]
  stocks: CoverageStock[]
  warning: string | null
  notice: string
  source: string
}

export type CompanyEvent = {
  symbol: string
  name: string
  subject: string
  description: string
  announced_at: string
  published: string
  fetched_at: string
  source: string
  origin: 'live' | 'archive'
  category: string
}

export type EventReport = {
  start_date: string
  end_date: string
  published: string | null
  fetched_at: string | null
  source: string
  live_available: boolean
  archive_available: boolean
  archive_days: string[]
  warning: string | null
  notice: string
  rows: CompanyEvent[]
}

const inventory = {
  queryKey: ['market', 'coverage'], queryFn: () => request<Coverage>('/market/coverage'),
  staleTime: 120_000, retry: false,
}

export function useCoverage() {
  return useQuery(inventory)
}

export function useMarketEvents() {
  return useQuery({
    queryKey: ['market', 'events'], queryFn: async () => {
      const report = await request<EventReport>('/market/events')
      return { ...report, rows: report.rows.map(item => ({ ...item,
        subject: disclosureText(item.subject), description: disclosureText(item.description),
      })) }
    },
    staleTime: 120_000, retry: false,
  })
}
// Some exchange releases contain encoded Kangxi radicals such as &#12198; (金).
// Decode numeric references as plain text without interpreting markup.
export function disclosureText(text: string) {
  return text.replace(/&#(x[\da-f]+|\d+);/gi, (raw, digits: string) => {
    const code = Number(digits.replace(/^x/i, '0x'))
    if (code < 32 || code > 0x10ffff || (code >= 0xd800 && code <= 0xdfff)) return raw
    const char = String.fromCodePoint(code)
    return code >= 0x2f00 && code <= 0x2fdf ? char.normalize('NFKC') : char
  })
}
