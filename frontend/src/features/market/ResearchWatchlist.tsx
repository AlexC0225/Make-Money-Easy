import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { RefreshCw } from 'lucide-react'
import { useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { api } from '../../api'
import type { WatchlistItem, WatchQuote } from '../../api/contracts'
import { useSession } from '../../shared/session/session'
import { StockAutocompleteInput } from '../../shared/ui/StockAutocompleteInput'
import { useDeskScope } from '../../workspace/scope'
import { DecisionArchive } from '../selection/DecisionArchive'
import { ForwardArchive } from '../selection/BreakoutStudy'
import { WatchTable } from './WatchTable'
import './ResearchWatchlist.css'

type Market = WatchQuote['market']
const marketOf = (stock: WatchlistItem): Market => stock.market === 'US' ? 'US' : 'TW'
const marketNames = { TW: '台股', US: '美股' }

async function resolveTW(input: string) {
  if (/^\d[\dA-Z]*$/.test(input)) return input
  const matches = (await api.searchStocks(input, 10)).filter(item => item.name.toUpperCase() === input)
  if (matches.length !== 1) throw new Error('請從搜尋結果選擇一檔台股，或輸入完整代碼。')
  return matches[0].code
}

export function ResearchWatchlist() {
  const { user, localPersonalMode } = useSession()
  const { scope } = useDeskScope()
  const [params, setParams] = useSearchParams()
  const cache = useQueryClient()
  const id = user!.id
  const [code, setCode] = useState('')
  const watchlist = useQuery({
    queryKey: ['watchlist', id], queryFn: () => api.getWatchlist(id), staleTime: 30_000, retry: false,
    refetchOnWindowFocus: 'always',
  })
  const stocks = watchlist.data ?? []
  const tw = stocks.filter(stock => marketOf(stock) === 'TW')
  const us = stocks.filter(stock => marketOf(stock) === 'US')
  const market: Market = localPersonalMode && params.get('watch_market') === 'US' ? 'US' : 'TW'
  const quotes = useQuery({
    queryKey: ['watchlist-quotes', id, stocks.map(stock => [marketOf(stock), stock.code])],
    queryFn: ({ signal }) => api.getWatchQuotes(id, signal),
    enabled: stocks.length > 0 && !watchlist.isError, staleTime: 60_000, gcTime: 0, retry: false,
    refetchInterval: 300_000,
  })
  const excluded = useQuery({
    queryKey: ['research-exclusions', id], queryFn: api.getResearchExclusions, staleTime: 60_000, retry: false,
    enabled: market === 'TW',
  })
  const refresh = () => Promise.all(['watchlist', 'research-exclusions', 'daily-selection', 'desk-ideas',
    'sync-targets', 'backtest-default-targets'].map(key => cache.invalidateQueries({ queryKey: [key] })))
  const add = useMutation({
    mutationFn: async ({ value, target, note }: { value: string; target: Market; note?: string }) => {
      const symbol = target === 'US' ? value.replace('.', '-') : await resolveTW(value)
      if (stocks.some(stock => marketOf(stock) === target && stock.code === symbol)) {
        throw new Error(symbol + ' 已在關注清單。')
      }
      return api.addWatchlist(id, symbol, note, target)
    },
    onSuccess: async (_, submitted) => {
      setCode(current => current.trim().toUpperCase() === submitted.value ? '' : current)
      await refresh()
    },
  })
  const remove = useMutation({
    mutationFn: (stock: WatchlistItem) => api.removeWatchlist(id, stock.code), onSuccess: refresh,
  })
  const restore = useMutation({ mutationFn: api.restoreResearchStock, onSuccess: refresh })
  const busy = add.isPending || remove.isPending || restore.isPending
  const rows = market === 'US' ? us : tw
  const removed = watchlist.isSuccess && remove.isSuccess && !stocks.some(stock => stock.id === remove.variables.id) ? remove.variables : null
  function switchMarket(next: Market) {
    if (next === market) return
    setCode('')
    add.reset()
    remove.reset()
    restore.reset()
    setParams(current => {
      const copy = new URLSearchParams(current)
      copy.set('watch_market', next)
      return copy
    }, { replace: true })
  }
  function changeCode(value: string) {
    setCode(value)
    if (add.isError || add.isSuccess) add.reset()
  }
  const refreshing = watchlist.isFetching || quotes.isFetching || excluded.isFetching
  return <>
    <section className="watch-list" aria-label="關注清單">
      <div className="wl-toolbar">
        <div className="wl-title">
          {localPersonalMode ? <><h1>關注與決策</h1><small>CCC、YA 共用清單</small></> : <h2>我的關注與排除</h2>}
        </div>
        <form onSubmit={event => {
          event.preventDefault()
          if (!code.trim() || busy) return
          remove.reset()
          add.mutate({ value: code.trim().toUpperCase(), target: market })
        }}>
          {market === 'TW' ? <label>
            <span className="wl-sr">關注股票</span>
            <StockAutocompleteInput value={code} placeholder="台股名稱或代碼" onChange={changeCode}
              onResolved={stock => changeCode(stock.code)} />
          </label> : <input aria-label="美股代碼" value={code} maxLength={8} autoComplete="off"
            placeholder="美股代碼，例如 AAPL" onChange={e => changeCode(e.target.value.toUpperCase())} />}
          <button type="submit" disabled={!code.trim() || busy || watchlist.isPending}>
            {add.isPending ? '加入中…' : '加入關注'}
          </button>
        </form>
      </div>
      <div className="wl-toolbar wl-markets">
        {localPersonalMode ? <div role="group" aria-label="關注市場">
          {(['TW', 'US'] as const).map(key => <button key={key} disabled={busy} type="button"
            onClick={() => switchMarket(key)} aria-pressed={market === key}>
            {marketNames[key]} <span>{watchlist.data && (key === 'TW' ? tw.length : us.length)}</span>
          </button>)}
        </div> : <strong>台股 {tw.length}</strong>}
        <button type="button" className="wl-reload" aria-label="重新讀取清單與收盤資料" title="重新讀取清單與收盤資料"
          disabled={refreshing || busy} onClick={() => {
            void watchlist.refetch()
            if (stocks.length) void quotes.refetch()
            if (market === 'TW') void excluded.refetch()
          }}><RefreshCw size={15} aria-hidden="true" />{refreshing ? '讀取中' : '重新讀取'}</button>
      </div>
      {market === 'US' && <small className="wl-privacy">下次排程會以代碼向 Yahoo Finance 查詢行情與新聞，不傳送帳戶或股數。</small>}
      {add.error && <p role="alert">{add.error.message}</p>}
      {remove.error && <p role="alert">{remove.error.message}</p>}
      {removed && marketOf(removed) === market && <p role="status">已移除 {removed.code}。
        <button type="button" className="wl-undo" disabled={busy} onClick={() =>
          add.mutate({ value: removed.code, target: market, note: removed.note ?? undefined })}>復原</button>
      </p>}
      {add.isSuccess && marketOf(add.data) === market && <p role="status">{add.data.code} 已加入關注。</p>}
      {watchlist.isPending ? <p role="status">讀取關注清單…</p> :
        watchlist.isError ? <p role="alert">無法讀取關注清單，請重新讀取。</p> :
        !rows.length ? <p className="wl-empty">尚未關注{marketNames[market]}。{market === 'US' ? '輸入美股代碼即可加入。' : '輸入名稱或代碼即可加入。'}</p> : <>
          {quotes.isError && <p role="alert">暫時讀不到收盤資料，仍可開啟個股研究。</p>}
          <WatchTable key={market} stocks={rows} market={market} quotes={quotes.isError ? undefined : quotes.data}
            owner={localPersonalMode ? scope : undefined} busy={busy} excluded={excluded.isError ? [] : excluded.data ?? []}
            onRemove={stock => { add.reset(); remove.mutate(stock) }} />
        </>}
      {market === 'TW' && <details className="wl-exclusions">
        <summary>已排除的台股 {excluded.isSuccess && '· ' + excluded.data.length}</summary>
        <small>排除只影響研究顯示與新進場，持股仍會自動檢查。移除關注不會排除股票。</small>
        {excluded.isError ? <p role="alert">無法讀取排除清單。請重新讀取。</p> : excluded.data?.map(symbol =>
          <div key={symbol}><span>{symbol}</span><button type="button" disabled={busy}
            onClick={() => restore.mutate(symbol)}>恢復參考</button></div>)}
        {restore.error && <p role="alert">{restore.error.message}</p>}
      </details>}
    </section>
    {localPersonalMode && <DecisionArchive />}
    {localPersonalMode && market === 'TW' && <ForwardArchive key={scope} />}
  </>
}
