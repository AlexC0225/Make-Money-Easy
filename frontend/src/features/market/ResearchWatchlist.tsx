import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { tapeLink } from '../intraday/session'
import { Link } from 'react-router-dom'
import { useState } from 'react'
import { api } from '../../api'
import { useSession } from '../../shared/session/session'
import { DecisionArchive } from '../selection/DecisionArchive'
import { Panel } from '../../shared/ui/Panel'
import { QueryStatus } from '../../shared/ui/QueryStatus'
import './research-tools.css'
import { StockAutocompleteInput } from '../../shared/ui/StockAutocompleteInput'

export function ResearchWatchlist() {
  const { user, localPersonalMode } = useSession()
  const [market, setMarket] = useState<'TW' | 'US'>('TW')
  const cache = useQueryClient()
  const [code, setCode] = useState('')
  const watchlist = useQuery({ queryKey: ['watchlist', user!.id], queryFn: () => api.getWatchlist(user!.id), staleTime: 60_000 })
  const excluded = useQuery({ queryKey: ['research-exclusions', user!.id], queryFn: api.getResearchExclusions, staleTime: 60_000 })
  const refresh = async () => {
    await cache.invalidateQueries({ queryKey: ['watchlist', user!.id] })
    await cache.invalidateQueries({ queryKey: ['research-exclusions', user!.id] })
    await cache.invalidateQueries({ queryKey: ['desk-ideas'] })
    await cache.invalidateQueries({ queryKey: ['sync-targets'] })
    await cache.invalidateQueries({ queryKey: ['backtest-default-targets'] })
  }
  const add = useMutation({
    mutationFn: (symbol: string) => api.addWatchlist(user!.id, symbol, undefined, market),
    onSuccess: async (_, submitted) => {
      setCode(current => current.trim() === submitted ? '' : current)
      await refresh()
    },
  })
  const remove = useMutation({ mutationFn: (symbol: string) => api.removeWatchlist(user!.id, symbol), onSuccess: refresh })
  const restore = useMutation({ mutationFn: api.restoreResearchStock, onSuccess: refresh })
  return <>
    {localPersonalMode && <DecisionArchive />}
    <Panel title="我的關注與排除" subtitle="個人研究偏好">
    <div className="watch-help"><p>台股排除清單只影響研究顯示與新入場，持倉仍會核對。</p>
    {localPersonalMode && <p>美股關注會在下次排程以代碼向 Yahoo Finance 查詢日線與新聞，不傳送股數或帳戶。代碼能否取得資料仍待核對。</p>}
    </div>
    <form className="watch-entry" onSubmit={event => {
      event.preventDefault()
      if (code.trim() && !add.isPending) add.mutate(code.trim())
    }}>
      {localPersonalMode && <label>市場<select aria-label="市場" disabled={add.isPending} value={market}
        onChange={e => { setMarket(e.target.value === 'US' ? 'US' : 'TW'); setCode(''); add.reset() }}>
        <option value="TW">台股</option><option value="US">美股</option></select></label>}
      {market === 'TW' ? <label>關注股票<StockAutocompleteInput value={code} placeholder="名稱或代碼" onChange={value => { setCode(value); if (add.isError) add.reset() }} onResolved={(stock) => setCode(stock.code)} /></label>
        : <label>美股代碼<input value={code} maxLength={8} placeholder="AAPL" onChange={e => { setCode(e.target.value.toUpperCase()); if (add.isError) add.reset() }} /></label>}
      <button type="submit" disabled={!code.trim() || add.isPending}>{add.isPending ? '加入中…' : '加入關注'}</button>
    </form>
    {add.error && <p role="alert">{add.error.message}</p>}
    <div className="watch-rows">
    <QueryStatus query={watchlist} label="關注股票" />
    {watchlist.data?.length === 0 ? <p>尚未加入關注股票。</p> : null}
    {watchlist.data?.map((stock) => <div className="research-watch-row" key={stock.market + stock.code}>
      <Link to={'/research?view=' + (stock.market === 'US' ? 'us' : 'chart') + '&symbol=' + encodeURIComponent(stock.code)}>
        <span>{stock.code}</span> {stock.market === 'US' ? '美股研究' : stock.name}</Link>
      {localPersonalMode && <Link to={tapeLink(stock.code, stock.market)}>分時走勢</Link>}
      <button type="button" disabled={remove.isPending} onClick={() => remove.mutate(stock.code)}>{remove.isPending && remove.variables === stock.code ? '移除中…' : '移除關注'}</button>
    </div>)}
    {remove.error && <p role="alert">{remove.error.message}</p>}
    </div>
    <details className="watch-rows"><summary>已排除股票</summary><QueryStatus query={excluded} label="個人排除" />
      {excluded.data?.length === 0 ? <p>尚未排除任何股票。</p> : null}
      {excluded.data?.map((symbol) => <div className="research-watch-row" key={symbol}>{symbol}
        <button type="button" disabled={restore.isPending} onClick={() => restore.mutate(symbol)}>恢復參考</button></div>)}
      {restore.error && <p role="alert">{restore.error.message}</p>}
    </details>
  </Panel></>
}
