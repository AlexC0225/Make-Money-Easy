import { useQuery } from '@tanstack/react-query'
import { isApiError, request } from '../../api/client'
import { useSession } from '../../shared/session/session'
import type { AssetScope } from '../portfolio/assetScope'
import type { Currency } from '../portfolio/assetTypes'

export type Idea = {
  id: string
  revision: string
  version: string
  code: string
  name: string
  market: 'TSEC' | 'OTC' | 'US'
  currency: Currency
  state: 'new' | 'ongoing' | 'observe' | 'lapsed'
  reasons: string[]
  source: string
  facts: null | {
    day: string; price: number; high: number; volume: number; average_volume: number
    change: number; ratio: number; breakout: boolean; surge: boolean
  }
  closes: number[]
  events: { day: string; text: string; kind: string; source: string }[]
  counter: string[]
  invalidation: string
  next_check: string
  scenario: null | {
    rule: string; label: string; floor: number; ceiling: number; exit_reference: number
    entry: string; exit: string
    entry_status?: 'upcoming' | 'elapsed' | 'unknown'; entry_date?: string | null
  }
}
type ScopeSummary = {
  total: number; checked: number; as_of: string | null; expected: string | null; issue: string | null
}
export type Screen = {
  tw: ScopeSummary & { revenue: string | null; disclosures: string | null }
  us: ScopeSummary & { movers: number; sources: string[]; event_gaps: number }
  holdings_known: boolean
  owner: AssetScope
  picks: Idea[]
  qualifying: number
  ongoing: Idea[]
  observe: Idea[]
  lapsed: Idea[]
  counts: Record<'observe' | 'ongoing' | 'lapsed', number>
}
export type Decision = {
  id: number; owner: AssetScope; evidence: Idea; created_at: string
  action: 'track' | 'skip'; note: string | null
}
export type Simulation = {
  budget: number; quantity: number; cash: number; cost: number; fee: number; fee_rate: number
  remaining: number; context: { imported_at: string }
}

export function useDailyIdeas(owner: AssetScope) {
  const { user } = useSession()
  return useQuery({
    queryKey: ['desk-ideas', user?.id, owner], retry: false, refetchOnWindowFocus: false, refetchOnReconnect: false, gcTime: 0,
    queryFn: ({ signal }) => request<Screen>('/desk/opportunities', { params: { owner }, cache: 'no-store', signal }),
  })
}

export function useDecisions(owner: AssetScope, before?: number) {
  const { user, localPersonalMode } = useSession()
  return useQuery({
    queryKey: ['desk-decisions', user?.id, owner, before], enabled: localPersonalMode && !!user,
    queryFn: ({ signal }) => request<{ rows: Decision[]; more: boolean }>('/desk/decisions', {
      signal, params: { owner, before }, cache: 'no-store',
    }),
    retry: false, gcTime: 0,
  })
}

export function ideaParams(idea: Idea, owner: AssetScope, validate = false) {
  const view = validate ? (idea.market === 'US' ? 'us-backtest' : 'backtest') : 'candidates'
  const params = new URLSearchParams({ view, symbol: idea.code, market: idea.market, owner,
    origin: idea.scenario ? 'opportunity' : 'event' })
  if (idea.scenario) params.set('candidate_strategy', idea.scenario.rule)
  return params
}

export const label = { TSEC: '上市', OTC: '上櫃', US: '美股' }
export const states = { new: '新線索', ongoing: '持續追蹤', observe: '觀察中', lapsed: '條件失效' }
export const money = (n: number) => n.toLocaleString('zh-TW', { maximumFractionDigits: 5 })
export const stamp = (s: string) => new Date(s).toLocaleString('zh-TW', {
  timeZone: 'Asia/Taipei', hourCycle: 'h23', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit',
})
export const scopeName = (scope: AssetScope) => scope === 'both' ? '一起' : scope
export function errorText(error: Error) {
  return isApiError(error) && [409, 422].includes(error.status) && typeof error.detail === 'string'
    ? error.detail : error.message
}
