import { useDeferredValue, useEffect, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Moon, Search, Settings, Sun, X } from 'lucide-react'
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import { api } from '../api'
import { researchStrategy } from '../features/strategies/researchStrategy'

export type Theme = 'night' | 'day'

function SymbolSearch() {
  const ref = useRef<HTMLDialogElement>(null)
  const input = useRef<HTMLInputElement>(null)
  const [term, setTerm] = useState('')
  const query = useDeferredValue(term.trim())
  const navigate = useNavigate()
  const stocks = useQuery({
    queryKey: ['stock-search', query],
    queryFn: () => api.searchStocks(query, 10),
    enabled: !!query && !/^[a-z]+$/i.test(query), staleTime: 60_000, retry: false,
  })
  const us = /^[A-Z][A-Z0-9]{0,9}([.-][A-Z0-9]{1,4})?$/i.test(query)
  const results = [
    ...(us ? [{ symbol: query.toUpperCase(), name: '美股研究', view: 'us' }] : []),
    ...(stocks.data ?? []).map(s => ({ symbol: s.code, name: s.name, view: 'chart' })),
  ]
  function show() {
    setTerm('')
    ref.current?.showModal()
    input.current?.focus()
  }
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== '/' || event.metaKey || event.ctrlKey || event.altKey ||
        document.querySelector('dialog[open]') ||
        (event.target instanceof Element && event.target.closest('input,textarea,select,[contenteditable]'))) return
      event.preventDefault()
      show()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])
  function open(row: typeof results[number]) {
    ref.current?.close()
    navigate('/research?view=' + row.view + '&symbol=' + encodeURIComponent(row.symbol))
  }
  return <>
    <button className="desk-search" type="button" aria-label="搜尋台美股" onClick={show}><Search size={16} /><span>搜尋台美股</span><kbd>/</kbd></button>
    <dialog ref={ref} className="desk-lookup" aria-label="查詢股票">
      <form onSubmit={e => { e.preventDefault(); if (results.length && term.trim() === query) open(results[0]) }}>
        <Search size={18} />
        <input ref={input} aria-label="股票名稱或代碼" value={term} maxLength={40} autoComplete="off"
          placeholder="輸入台股名稱、代碼或美股代碼" onChange={e => setTerm(e.target.value)} />
        <button type="button" aria-label="關閉搜尋" onClick={() => ref.current?.close()}><X size={18} /></button>
      </form>
      {term.trim() === query && results.map(row => <button type="button" key={row.view + row.symbol} onClick={() => open(row)}>
        <strong>{row.symbol}</strong> {row.name}</button>)}
      {query && !results.length && <p role="status">{stocks.isFetching ? '查詢中…' : stocks.isError ? '無法查詢股票。' : '找不到標的。'}</p>}
      {us && <small>開啟美股研究只帶入代碼，按下分析後才會查詢所選行情來源。</small>}
    </dialog>
  </>
}

export function DeskHeader({ theme, onTheme }: { theme: Theme; onTheme: (theme: Theme) => void }) {
  const { pathname } = useLocation()
  const [params] = useSearchParams()
  const view = params.get('view')
  const active = pathname === '/investments' ? (view === 'history' ? 'history' : !view || view === 'holding' ? 'home' : '')
    : pathname.startsWith('/backtests') ? 'strategy'
    : pathname !== '/research' ? '' : view === 'watchlist' ? 'watchlist'
    : view === 'validation' || view === 'backtest' || view === 'us-backtest' ? 'strategy' : 'explore'
  const nextTheme = theme === 'night' ? 'day' : 'night'
  const switchText = nextTheme === 'day' ? '切換至日間模式' : '切換至夜間模式'
  const symbol = params.get('symbol')
  const context = new URLSearchParams({ view: view === 'us' || view === 'us-backtest' ? 'us-backtest'
    : view === 'validation' ? 'validation' : symbol || view === 'backtest' ? 'backtest' : 'validation' })
  if (symbol && pathname === '/research') context.set('symbol', symbol)
  if (pathname === '/research' && (params.has('candidate_strategy') || params.has('candidate_batch'))) {
    context.set('candidate_strategy', researchStrategy(params))
  }
  const tabs = [
    ['home', '/investments', '資產總覽'],
    ['explore', '/research?view=market', '市場探索'],
    ['watchlist', '/research?view=watchlist', '關注清單'],
    ['strategy', '/research?' + context, '策略驗證'],
    ['history', '/investments?view=history', '股數紀錄'],
  ]
  return <header className="desk-header"><div className="desk-bar">
    <div className="desk-brand"><svg viewBox="0 0 32 26" fill="currentColor" aria-hidden="true">
      <path d="M1 23V12L8 5v18zm11 0V8l7-7v22zm11 0V12l7-7v18z" /></svg>MME</div>
    <nav aria-label="主要功能">{tabs.map(([key, to, label]) =>
      <Link key={key} to={to} aria-current={active === key ? 'page' : undefined}>{label}</Link>)}</nav>
    <div className="desk-utils">
      <SymbolSearch />
      <button className="desk-icon" type="button" aria-label={switchText} title={switchText} onClick={() => onTheme(nextTheme)}>
        {theme === 'night' ? <Sun size={18} /> : <Moon size={18} />}</button>
      <Link className="desk-icon" to="/settings" title="設定" aria-label="設定"><Settings size={18} /></Link>
    </div>
  </div></header>
}
