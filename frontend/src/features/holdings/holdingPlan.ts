import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { isApiError, request } from '../../api/client'
import type { AssetOwner, AssetPosition } from '../portfolio/assetTypes'
import { checksKey } from './holdingChecks'
import { insightKey, type HoldingPlan } from './holdingInsights'

type Revision = { version: string; plan: HoldingPlan }
export const responses = { exit: '全數退出', trim: '部分減碼，保留核心部位', hold: '繼續持有' }
const versionsKey = ['personal-assets', 'plans', 'history']

export function usePlanVersions(owner: AssetOwner, { currency, symbol }: AssetPosition, enabled: boolean) {
  return useQuery({
    queryKey: [...versionsKey, owner, currency, symbol],
    enabled, retry: false, gcTime: 0,
    queryFn: ({ signal }) => request<{ versions: Revision[] }>('/personal-assets/plans/history', {
      signal, cache: 'no-store', method: 'POST', body: JSON.stringify({ owner, currency, symbol }),
    }),
  })
}

export function useSavePlan(owner: AssetOwner, { currency, symbol }: AssetPosition) {
  const client = useQueryClient()
  return useMutation({
    mutationFn: ({ plan, importedAt, version }: { plan: HoldingPlan; importedAt: string; version?: string }) =>
      request<Revision>('/personal-assets/plan', {
        method: 'PUT', body: JSON.stringify({ owner, currency, symbol, plan, imported_at: importedAt, version: version ?? null }),
      }),
    onSuccess: () => {
      client.removeQueries({ queryKey: ['personal-assets', 'research', currency, symbol, owner], type: 'inactive' })
      // The private write is complete. Slow public quote refreshes must not block the form.
      for (const queryKey of [insightKey, checksKey, versionsKey]) void client.invalidateQueries({ queryKey })
    },
    onError: error => {
      if (isApiError(error) && error.status === 409) {
        void client.invalidateQueries({ queryKey: ['personal-assets'] })
      }
    },
  })
}
