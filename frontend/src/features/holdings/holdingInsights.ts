import { useEffect } from 'react'
import { useQuery } from '@tanstack/react-query'
import { request } from '../../api/client'
import type { AssetOwner, AssetPosition } from '../portfolio/assetTypes'

export const rules = { low10: '前 10 日低點', low20: '前 20 日低點', sma200: '200 日均線' } as const
export type ExitRule = keyof typeof rules
export type HoldingPlan = {
  exit_rule?: ExitRule | null
  reasons: string[]
  thesis: string
  review: string
  invalidation: string
  response?: 'exit' | 'trim' | 'hold' | null
}
export type HoldingReading = {
  plan?: HoldingPlan
  version?: string
  name?: string
  reason?: string
  level: 'unknown' | 'warning' | 'normal'
  status: string
  explanation: string
  close?: number | null
  support?: number | null
  as_of?: string | null
  prices?: number[]
}
type Readings = { imported_at: string | null; insights: Record<string, HoldingReading> }
export const insightKey = ['personal-assets', 'insights']
export function holdingKey(owner: AssetOwner, position: AssetPosition) {
  return [owner, position.currency, position.symbol].join(':')
}

export function useHoldingInsights(snapshotTime?: string) {
  const query = useQuery({
    queryKey: insightKey,
    queryFn: async ({ signal }) => {
      const data = await request<Readings>('/personal-assets/insights', { signal, cache: 'no-store' })
      for (const row of Object.values(data.insights)) {
        row.reason = row.plan?.reasons.join('、') || (row.plan?.thesis ? '自訂' : undefined)
      }
      return data
    },
    gcTime: 0, staleTime: 60_000, refetchInterval: 300_000, retry: false,
  })
  const time = query.data?.imported_at
  const refetch = query.refetch
  useEffect(() => {
    if (snapshotTime && time !== undefined && time !== snapshotTime) void refetch()
  }, [snapshotTime, time, refetch])
  const ready = !query.isError && (!snapshotTime || time === snapshotTime)
  const insights: Record<string, HoldingReading> = ready && query.data ? query.data.insights : {}
  return { insights, time, loading: query.isPending, failed: query.isError, refetch }
}
