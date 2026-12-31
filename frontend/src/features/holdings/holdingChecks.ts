import { useQuery } from '@tanstack/react-query'
import { request } from '../../api/client'
import type { AssetOwner, Currency } from '../portfolio/assetTypes'
import type { ExitRule } from './holdingInsights'
import { useAccountAssets } from './holdingResearch'

export type CheckItem = {
  id: string
  kind: 'price' | 'event' | 'allocation' | 'exit' | 'gap' | 'plan'
  state: 'new' | 'ongoing' | 'review' | 'unknown'
  title: string
  detail: string
  next_check: string
  source: string
  as_of: string | null
}
export type HoldingCheck = {
  owner: AssetOwner
  currency: Currency
  symbol: string
  weight: number
  source: string
  as_of: string | null
  expected_date: string | null
  close: number | null
  change_pct: number | null
  impact_estimate: number | null
  support10: number | null
  support20: number | null
  sma200: number | null
  event_scope: string
  event_as_of: string | null
  level: 'warning' | 'unknown' | 'normal'
  status: string
  exit_rule: ExitRule | null
  exit_status: 'unconfirmed' | 'triggered' | 'clear' | 'unknown'
  exit_threshold: number | null
  plan_version: string | null
  items: CheckItem[]
  gaps: string[]
}

type Response = { imported_at: string | null; checks: Record<string, HoldingCheck> }
export const checksKey = ['personal-assets', 'checks']
export function useHoldingChecks(importedAt: string) {
  // Subscribe to the active snapshot without fetching it a second time. A failed
  // sync keeps the last import time, but invalidates any prior exit decision.
  const account = useAccountAssets(false)
  const sync = account.data?.sync
  const blocked = account.isError || account.data?.stale || sync?.failed || sync?.status === 'unknown'
  const query = useQuery({
    queryKey: [...checksKey, importedAt, blocked],
    queryFn: ({ signal }) => request<Response>('/personal-assets/checks', { signal, cache: 'no-store' }),
    staleTime: 60_000, refetchInterval: 300_000, refetchOnWindowFocus: true, retry: false, gcTime: 0,
  })
  const mismatch = account.isError || (!!query.data && query.data.imported_at !== importedAt)
  const checks = !query.isError && !mismatch && query.data ? query.data.checks : {}
  return { ...query, checks, mismatch }
}

export function checkPriority(item: CheckItem) {
  if (item.kind === 'exit') return 0
  if (item.kind === 'price') return item.state === 'new' ? 1 : 2
  if (item.kind === 'event' && item.state === 'new') return 3
  if (item.kind === 'gap') return 4
  if (item.kind === 'plan') return 5
  return 6
}

export function statusText(check?: HoldingCheck) {
  if (!check) return '待核對'
  if (check.exit_status === 'triggered') return '已觸發退出條件'
  if (check.items.some(item => item.kind === 'price')) return check.gaps.length ? '價格提醒 · 有缺口' : '價格提醒'
  if (check.gaps.length) return '資料待核對'
  if (check.items.some(item => item.kind === 'event')) return '事件待核對'
  if (check.items.some(item => item.kind === 'plan')) return '核對持有理由'
  if (check.items.some(item => item.kind === 'allocation')) return '留意比重'
  return check.level === 'normal' ? '未見價格警訊' : check.status
}
