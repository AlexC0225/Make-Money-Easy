import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { useState } from 'react'
import { api } from '../../api'
import { useSession } from '../../shared/session/session'
import { Panel } from '../../shared/ui/Panel'
import { QueryStatus } from '../../shared/ui/QueryStatus'
import { StockAutocompleteInput } from '../../shared/ui/StockAutocompleteInput'

export function ResearchWatchlist() {
  const { user } = useSession()
  const cache = useQueryClient()
  const [code, setCode] = useState('')
  const watchlist = useQuery({ queryKey: ['watchlist', user!.id], queryFn: () => api.getWatchlist(user!.id) })
  const excluded = useQuery({ queryKey: ['research-exclusions', user!.id], queryFn: api.getResearchExclusions })
  const refresh = async () => {
    await cache.invalidateQueries({ queryKey: ['watchlist', user!.id] })
    await cache.invalidateQueries({ queryKey: ['research-exclusions', user!.id] })
    await cache.invalidateQueries({ queryKey: ['sync-targets'] })
    await cache.invalidateQueries({ queryKey: ['backtest-default-targets'] })
  }
  const add = useMutation({ mutationFn: () => api.addWatchlist(user!.id, code.trim()), onSuccess: async () => { setCode(''); await refresh() } })
  const remove = useMutation({ mutationFn: (symbol: string) => api.removeWatchlist(user!.id, symbol), onSuccess: refresh })
  const restore = useMutation({ mutationFn: api.restoreResearchStock, onSuccess: refresh })
  return <Panel title="我的關注與排除" subtitle="個人研究偏好">
    <p>關注股票仍須通過精選資格；排除只影響你的精選顯示與新入場，不停止持倉監控。</p>
    <div className="inline-actions"><label>關注股票<StockAutocompleteInput value={code} onChange={setCode} onResolved={(stock) => setCode(stock.code)} /></label>
      <button type="button" disabled={!code.trim() || add.isPending} onClick={() => add.mutate()}>加入關注</button></div>
    <QueryStatus query={watchlist} label="關注股票" />
    {watchlist.data?.length === 0 ? <p>尚未加入關注股票。</p> : null}
    {watchlist.data?.map((stock) => <div className="research-watch-row" key={stock.code}>
      <Link to={`/research?view=chart&symbol=${encodeURIComponent(stock.code)}`}><span>{stock.code}</span> {stock.name}</Link>
      <button type="button" disabled={remove.isPending} onClick={() => remove.mutate(stock.code)}>移除關注</button>
    </div>)}
    <details><summary>已排除股票</summary><QueryStatus query={excluded} label="個人排除" />
      {excluded.data?.length === 0 ? <p>尚未排除任何股票。</p> : null}
      {excluded.data?.map((symbol) => <div className="research-watch-row" key={symbol}>{symbol}
        <button type="button" disabled={restore.isPending} onClick={() => restore.mutate(symbol)}>恢復參考</button></div>)}
    </details>
    {add.error || remove.error || restore.error ? <p role="alert">{(add.error ?? remove.error ?? restore.error)?.message}</p> : null}
  </Panel>
}
