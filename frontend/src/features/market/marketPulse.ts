import { useQuery } from '@tanstack/react-query'
import { request } from '../../api/client'

export type PulseMember = {
  code: string
  name: string
  close: number
  change: number
  volume_ratio: number | null
  breakout: boolean | null
  surge: boolean | null
}

export type PulseIndustry = {
  industry: string
  count: number
  up: number
  median_return: number
  leaders: PulseMember[]
}

type MarketSummary = {
  expected: string | null
  as_of: string | null
  total: number
  compared: number
  issue: string | null
  sources: string[]
}

export type USMovers = MarketSummary & {
  leaders: PulseMember[]
  scope: string
  fetched_at: string | null
}

export type MarketPulse = MarketSummary & {
  previous: string | null
  priced: number
  coverage: number | null
  up: number | null
  flat: number | null
  down: number | null
  turnover: number | null
  history_count: number
  volume_count: number | null
  breakout_count: number | null
  both_count: number | null
  industries: PulseIndustry[]
  missing_dates: string[]
  gaps: { date: string; missing: number }[]
  us: USMovers
}

export function useMarketPulse() {
  return useQuery({
    queryKey: ['market', 'pulse'],
    queryFn: () => request<MarketPulse>('/desk/pulse'),
    staleTime: 120_000,
    retry: false,
  })
}

export const count = (value: number) => value.toLocaleString('zh-TW')
export const percent = (value: number) => (value > 0 ? '+' : '') + (value * 100).toFixed(1) + '%'

export function turnover(value: number | null) {
  if (value == null) return '—'
  const [unit, label] = value >= 1e8 ? [1e8, '億'] : value >= 1e4 ? [1e4, '萬'] : [1, '元']
  return (value / unit).toLocaleString('zh-TW', { maximumFractionDigits: 1 }) + ' ' + label
}

export function volumeText(value: number | null) {
  if (value == null) return '量比待核對'
  // A value just below 1.5 must never appear to qualify after rounding.
  if (value < 1.5 && value >= 1.495) return '量比略低於 1.5 倍'
  return '量比 ' + value.toLocaleString('zh-TW', { minimumFractionDigits: 1, maximumFractionDigits: 2 }) + ' 倍'
}
