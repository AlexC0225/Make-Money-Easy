import type { AssetOwner } from '../types/personalAssets'

export type RouteKey = 'growth' | 'industry' | 'event' | 'momentum' | 'pattern'

export type Candidate = {
  code: string
  name: string
  industry: string | null
  close: number | null
  held: boolean
  watching: boolean
  warning: boolean
  update: string | null
  new_signal: boolean
  priority: 'P0' | 'P1' | 'P2'
  why: string[]
  supported: boolean
  has_evidence: boolean
  hits: { route: RouteKey; rank: number; score: number; new: boolean; reasons: string[]; risks: string[] }[]
}

export type Sample = {
  count: number
  days: number
  non_overlapping_windows: number
  evaluated_days: number
  sufficient: boolean
  missing: number
  pending: number
  coverage: number | null
  benchmark_coverage: number | null
  mean: number | null
  median: number | null
  worst: number | null
  win_rate: number | null
  benchmark: number | null
  excess: number | null
}

type Stage = {
  start: string | null
  end: string | null
  sessions: number
  routes: Record<RouteKey, Record<'5' | '20', Sample>>
}

export type SelectionBatch = {
  owner: AssetOwner
  batch_id: string
  as_of: string
  version: string
  started_at: string
  previous_day: string | null
  universe: number
  confirmed: number
  eligible: number
  shortlisted: number
  routes: Record<RouteKey, {
    label: string
    evaluated: number
    qualified: number
    ranked: number
    excluded: Record<string, number>
  }>
  candidates: Candidate[]
  queue: string[]
  focus: string[]
  validation_current: boolean
  validation: {
    as_of: string
    batch_id: string
    costs: { capital: number; fee_rate: number; tax_rate: number; slippage_bps: number; minimum_fee: number }
    in_sample: Stage
    out_of_sample: Stage
    minimums: { count: number; days: number; coverage: number }
  } | null
  stale: boolean
  notices: string[]
}

export type SelectionResponse = SelectionBatch | { owner: AssetOwner; batch_id: null; message: string }

export const thresholds: Record<RouteKey, string> = {
  growth: '月營收年增至少 15%、月增為正，營益率至少 5%。缺營業利益時改看毛利率至少 20%。',
  industry: '同業至少 3 檔，20 日報酬中位數為正且領先全池至少 1 個百分點，六成站上月線。個股站上月線且表現不落後同業中位數。',
  event: '近 7 個曆日的公告主旨明確提及訂單、得標、許可、量產或上修財測，排除未定與反向訊息。',
  momentum: '20 日漲幅至少 5% 且領先全池中位數至少 3 個百分點，60 日報酬為正。收盤高於 20 日線、20 日線高於 60 日線，量比至少 1.2 倍。',
  pattern: '前 20 日區間寬度不超過 15%，收盤突破區間上緣並站上 60 日線，量比至少 1.5 倍。',
}
