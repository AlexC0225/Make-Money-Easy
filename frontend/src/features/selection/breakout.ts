import { useQuery } from '@tanstack/react-query'
import { request } from '../../api/client'
import { useSession } from '../../shared/session/session'
import type { AssetScope } from '../portfolio/assetScope'

export const stages = {
  pending: '待核對開盤', skipped: '未買入', open: '持有中', exit_pending: '等賣出', closed: '已賣出',
}

export type Trade = {
  signal_date: string
  entry_check_date?: string | null
  opening?: number | null
  floor: number
  ceiling: number
  ratio: number
  status: keyof typeof stages
  reason: string
  quantity: number
  buy_date: string | null
  buy_price: number | null
  sell_date: string | null
  sell_price: number | null
  exit_signal_date: string | null
  exit_misses?: unknown[]
  pnl: number | null
  return_rate: number | null
}

type FollowUp = Trade & {
  code: string; name: string; market: string; first_seen: string; version: string; planned_entry: string | null
  unchecked_days: number; volume_conflicts: number; source: string
}

export type Forward = {
  as_of: string | null; rows: FollowUp[]; total: number; counts: Record<Trade['status'], number>; issue?: string | null
  performance?: { closed_count: number; win_rate: number | null; mean_return: number | null; worst_return: number | null }
}

export type Report = {
  start: string; end: string; capital: number; equity: number; total_return: number | null; max_drawdown: number | null
  signal_count: number; closed_count: number; win_rate: number | null; fees: number; taxes: number; slippage: number
  missing_days: number; unchecked_days: number; volume_conflicts: number
  curve: {date: string; equity: number}[]
  trades: Trade[]
  market_groups?: { label: string; closed_count: number; mean_return: number; worst_return: number }[]
}

export type History = {
  code: string; name: string; market: string; version: string; as_of: string; source: string
  capital_source: 'account' | 'standard'; capital_note: string; report: Report; periods: Report[]
  costs: { slippage_bps: number; total_return: number | null }[]
  warnings: string[]; data_version: string
  prior?: { data_version: string; as_of: string } | null
}

export function useBreakoutHistory(code: string, owner: AssetScope, years: number, version?: string) {
  const { user } = useSession()
  return useQuery({
    queryKey: ['desk-breakout', user?.id, code, owner, years, version],
    queryFn: ({ signal }) => request<History>('/desk/breakout/history', {
      params: {code, owner, years, data_version: version}, signal, cache: 'no-store',
    }),
    retry: false, gcTime: 0, refetchOnWindowFocus: false,
  })
}

export function useForward(params: { code?: string; search?: string; offset: number; limit: number }) {
  const { user } = useSession()
  return useQuery({
    queryKey: ['desk-forward', user?.id, params],
    queryFn: ({ signal }) => request<Forward>('/desk/breakout/forward', {
      params, signal, cache: 'no-store',
    }),
    retry: false, gcTime: 0, staleTime: 30_000,
  })
}
