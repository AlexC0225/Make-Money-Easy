import { useQuery } from '@tanstack/react-query'
import { request } from '../../api/client'
import { useSession } from '../../shared/session/session'
import type { AssetOwner, Currency } from './assetTypes'

export const labels = ['待確認', '買進', '賣出', '移轉', '拆併股或配股', '資料更正'] as const
type Holding = { currency: Currency; symbol: string; shares: string }
export type Change = {
  id: string
  owner: AssetOwner
  currency: Currency
  symbol: string
  imported_at: string
  previous_at: string
  before: string | null
  after: string | null
  delta: string | null
  annotation: typeof labels[number]
}
export type History = {
  count: number
  baseline: { imported_at: string; positions: Record<AssetOwner, Holding[]> } | null
  latest_at: string | null
  sheet_modified_at: string | null
  events: Change[]
}

// Keep exact share counts, including fractional changes beyond JS number precision.
export function shares(value: string | null) {
  if (value === null) return '未列出'
  const [whole, decimals = ''] = value.split('.')
  const fraction = decimals.replace(/0+$/, '')
  return whole.replace(/\B(?=(\d{3})+(?!\d))/g, ',') + (fraction ? '.' + fraction : '') + ' 股'
}

export function useShareHistory() {
  const { user, localPersonalMode } = useSession()
  const queryKey = ['personal-assets', 'history', user?.id] as const
  const query = useQuery({
    queryKey,
    queryFn: ({ signal }) => request<History>('/personal-assets/history', { signal, cache: 'no-store' }),
    enabled: !!user && localPersonalMode,
    retry: false, gcTime: 0, refetchOnWindowFocus: 'always', refetchInterval: 60_000,
  })
  return { query, queryKey, user, localPersonalMode }
}
