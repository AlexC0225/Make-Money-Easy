import { useIsMutating, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { isApiError, request } from '../../api/client'
import type { AssetOwner, AssetPosition, Currency, PersonalAssetsResponse } from '../portfolio/assetTypes'
import type { HoldingPlan, HoldingReading } from './holdingInsights'
import { useSession } from '../../shared/session/session'

export type ResearchDocument = {
  id: string
  kind: 'revenue' | 'income' | 'disclosure' | 'filing' | 'quarterly' | 'etf' | 'market'
  source: string
  announced_at?: string | null
  published: string
  text: string
  truncated: boolean
}
export type Finding = {
  ref: string
  topic: string
  nature: string
  observation: string
  quote: string
  follow_up: string
}
export type PublicReport = {
  symbol: string
  revision: string
  documents: ResearchDocument[]
  limitations: string[]
  analysis: {
    status: string
    generated_at?: string
    message?: string
    model?: string
    findings?: Finding[]
  }
}
type Report = PublicReport & {
  owner: AssetOwner
  currency: Currency
  imported_at: string
  review: {
    checks: { term: string; references: string[]; status: string }[]
    plan: HoldingPlan | null
    technical: HoldingReading
  }
}
type Connection = { connection: 'configured' | 'not_connected' | 'unavailable' | 'consent_required' | 'login_required' }
const endpoint = '/personal-assets/research'

export function useAccountAssets(enabled = true) {
  const { user } = useSession()
  return useQuery({
    queryKey: ['personal-assets', user?.id],
    queryFn: ({ signal }) => request<PersonalAssetsResponse>('/personal-assets', { signal, cache: 'no-store' }),
    enabled: enabled && !!user,
    gcTime: 0, retry: false, refetchOnWindowFocus: 'always', refetchInterval: 60_000,
  })
}

export function useHoldingResearch(owner: AssetOwner, position: AssetPosition, importedAt: string, planVersion?: string) {
  const { currency, symbol } = position
  async function read(revision?: string) {
    const payload = { owner, currency, symbol, generate: !!revision, expected_revision: revision }
    const data = await request<Report>(endpoint, { method: 'POST', cache: 'no-store', body: JSON.stringify(payload) })
    if (data.owner !== owner || data.symbol !== symbol || data.currency !== currency || data.imported_at !== importedAt) {
      throw new Error('持股快照已更新，請重新讀取資產。')
    }
    return data
  }
  return usePublicResearch(currency, symbol, owner, [importedAt, planVersion], read, currency === 'TWD')
}

export function usePublicResearch<T extends PublicReport>(
  currency: Currency, symbol: string, owner: AssetOwner, context: (string | undefined)[],
  read: (revision?: string) => Promise<T>, autoRead: boolean,
) {
  const client = useQueryClient()
  const company = ['personal-assets', 'research', currency, symbol]
  const queryKey = [...company, owner, ...context]
  const busy = useIsMutating({ mutationKey: company }) > 0
  const connection = useQuery({
    queryKey: ['personal-assets', 'chatgpt-status'],
    queryFn: () => request<Connection>(endpoint + '/status', { cache: 'no-store' }),
    retry: false, staleTime: 30_000, refetchOnWindowFocus: 'always',
  })
  // Never put generation in a query. Remounts, focus events and retries only read public data.
  const preview = useQuery({
    queryKey, queryFn: () => read(), enabled: autoRead,
    retry: false, staleTime: 60_000, gcTime: 120_000, refetchOnWindowFocus: false,
  })
  const generation = useMutation({
    mutationKey: company, retry: false, gcTime: 0, networkMode: 'always',
    mutationFn: (revision: string) => read(revision),
    onSuccess: async data => {
      await client.cancelQueries({ queryKey, exact: true })
      client.setQueryData<T>(queryKey, data)
      if (data.analysis.status === 'generated' || data.analysis.status === 'cached') {
        // Only public findings are shared server-side. Each account fetches its own review.
        await client.invalidateQueries({ queryKey: company, predicate: q =>
          q.queryKey.some((part, index) => part !== queryKey[index]) })
      }
      if (data.analysis.status === 'not_connected') void connection.refetch()
    },
    onError: error => {
      if (isApiError(error) && error.status === 409) {
        void client.invalidateQueries({ queryKey: ['personal-assets'] })
      }
    },
  })
  const data = preview.isError ? undefined : preview.data
  const connected = connection.data?.connection === 'configured' && !connection.isError
  const allowed = connected && !!data?.documents.length && !!data.revision &&
    !data.analysis.findings?.length && data.analysis.status !== 'cache_error' &&
    !busy && !preview.isFetching && !generation.isError
  function generate() {
    if (allowed && !client.isMutating({ mutationKey: company })) generation.mutate(data.revision)
  }
  function refresh() {
    generation.reset()
    void connection.refetch()
    void preview.refetch()
  }
  return {
    data, generate, refresh, allowed, busy, connected, connection: connection.data?.connection,
    checking: connection.isPending, loading: preview.isFetching, error: preview.error ?? generation.error,
  }
}
