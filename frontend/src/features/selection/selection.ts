import { useQueries, useQuery } from '@tanstack/react-query'
import { api } from '../../api'
import { request } from '../../api/client'
import { useSession } from '../../shared/session/session'
import { useDeskPositions } from '../../workspace/scope'
import { useCoverage, type CoverageStock } from '../market/coverage'
import type { AssetOwner } from '../portfolio/assetTypes'

export type SelectionBatch = {
  owner: AssetOwner
  batch_id: string
  as_of: string
  queue: string[]
  stale: boolean
  candidates: { code: string; new_signal: boolean; warning: boolean; update: string | null }[]
}
type SelectionResponse = SelectionBatch | { owner: AssetOwner; batch_id: null; message: string }

export function useOpportunities() {
  const { user } = useSession()
  const positions = useDeskPositions()
  const coverage = useCoverage()
  const excluded = useQuery({
    queryKey: ['research-exclusions', user?.id], queryFn: api.getResearchExclusions,
    staleTime: 30_000, enabled: !!user, retry: false,
  })
  const batches = useQueries({
    queries: positions.owners.map(owner => ({
      queryKey: ['daily-selection', user?.id, owner], enabled: !!user,
      staleTime: 120_000, gcTime: 0, retry: false,
      queryFn: ({ signal }: { signal: AbortSignal }) =>
        request<SelectionResponse>('/selection', { params: { owner }, cache: 'no-store', signal }),
    })),
  })
  const updates = new Map<string, SelectionBatch['candidates'][number]>()
  const evidence = new Map<string, SelectionBatch>()
  for (const { data } of batches) {
    if (!data?.batch_id || data.stale || data.as_of !== coverage.data?.as_of) continue
    for (const row of data.candidates) updates.set(row.code, row)
    for (const code of data.queue) evidence.set(code, data)
  }
  const all = coverage.data?.stocks.filter(stock => stock.matched_strategies.length > 0) ?? []
  const hidden = new Set(excluded.data)
  const visible = all.filter(stock => !hidden.has(stock.code) || positions.held.has(stock.code))
  function priority(stock: CoverageStock) {
    const update = updates.get(stock.code)
    if (positions.held.has(stock.code) && (update?.new_signal || update?.update)) return 0
    if (positions.watching.has(stock.code)) return 1
    if (update?.new_signal) return 2
    return 3
  }
  function best(stock: CoverageStock) {
    return Math.min(...Object.values(stock.ranks))
  }
  const ordered = visible.sort((left, right) => priority(left) - priority(right)
    || right.matched_strategies.length - left.matched_strategies.length
    || best(left) - best(right) || left.code.localeCompare(right.code))
  return { ...positions, coverage, updates, evidence, ordered, hiddenCount: all.length - visible.length,
    loading: coverage.isPending || positions.watch.isPending || excluded.isPending || batches.some(q => q.isPending),
    incomplete: positions.watch.isError || excluded.isError || batches.some(q => q.isError || !q.data?.batch_id || q.data.stale) }
}
