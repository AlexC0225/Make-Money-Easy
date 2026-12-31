import { useQuery } from '@tanstack/react-query'
import { api } from '../api'
import { useSession } from '../shared/session/session'
import { useAssetScope } from '../features/portfolio/assetScope'
import { useAccountAssets } from '../features/holdings/holdingResearch'
import type { AssetOwner } from '../features/portfolio/assetTypes'

export function useDeskScope() {
  const [scope, setScope] = useAssetScope()
  const owners: AssetOwner[] = scope === 'both' ? ['CCC', 'YA'] : [scope]
  return { scope, setScope, owners }
}

export function useDeskPositions() {
  const { user } = useSession()
  const account = useDeskScope()
  const assets = useAccountAssets()
  const watch = useQuery({
    queryKey: ['watchlist', user?.id], queryFn: () => api.getWatchlist(user!.id),
    enabled: !!user, staleTime: 30_000, retry: false,
  })
  const positions = account.owners.flatMap(owner =>
    (assets.data?.snapshot?.summaries[owner].positions ?? []).map(position => ({ owner, position })))
  const held = new Set(positions.flatMap(({ position }) => position.currency === 'TWD' ? [position.symbol] : []))
  const watching = new Set(watch.data?.filter(stock => stock.market !== 'US').map(stock => stock.code) ?? [])
  return { ...account, assets, watch, positions, held, watching }
}
