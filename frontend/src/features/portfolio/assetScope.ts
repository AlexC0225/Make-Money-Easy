import { useEffect } from 'react'
import { useSearchParams } from 'react-router-dom'

export type AssetScope = 'CCC' | 'YA' | 'both'

export function useAssetScope() {
  const [params, setParams] = useSearchParams()
  const candidate = params.get('owner') ?? sessionStorage.getItem('mme.assets.owner')
  const scope: AssetScope = candidate === 'YA' || candidate === 'both' ? candidate : 'CCC'
  // Holding research can switch between individual plans without changing the overview's scope.
  const researching = params.get('view') === 'holding'
  useEffect(() => {
    if (!researching) sessionStorage.setItem('mme.assets.owner', scope)
  }, [researching, scope])
  function change(next: AssetScope) {
    setParams(current => {
      const updated = new URLSearchParams(current)
      updated.delete('account')
      updated.delete('detail')
      updated.delete('edit')
      if (updated.get('view') === 'candidates' && updated.has('origin')) {
        for (const key of ['symbol', 'market', 'origin', 'candidate_strategy']) updated.delete(key)
      }
      updated.set('owner', next)
      return updated
    }, { replace: true })
  }
  return [scope, change] as const
}
