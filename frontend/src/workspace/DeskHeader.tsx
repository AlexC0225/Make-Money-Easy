import { useDeferredValue, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Moon, Search, Settings, Sun, X } from 'lucide-react'
import { Link, useLocation, useNavigate, useNavigationType, useSearchParams } from 'react-router-dom'
import { api } from '../api'
import { tapeLink } from '../features/intraday/session'
import { stockLink, validationContext } from '../features/strategies/researchStrategy'
import { companyHome, companyViews, researchView } from './researchNavigation'
import { useDeskScope } from './scope'

export type Theme = 'night' | 'day'

function SymbolSearch({ owner, tape }: { owner: string; tape: boolean }) {
  const ref = useRef<HTMLDialogElement>(null)
  const input = useRef<HTMLInputElement>(null)
  const [term, setTerm] = useState('')
  const query = useDeferredValue(term.trim())
  const [cursor, setCursor] = useState(0)
  const ready = query === term.trim()
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const { pathname } = useLocation()
  const view = pathname === '/research' ? researchView(params) : null
  const twView = view === 'revenue' || view === 'disclosures' ? view : 'chart'
  const stocks = useQuery({
    queryKey: ['stock-search', query],
    queryFn: () => api.searchStocks(query, 10),
    enabled: !!query && !/^[a-z]+$/i.test(query), staleTime: 60_000, retry: false,
  })
  const us = /^[A-Z][A-Z0-9]{0,9}([.-][A-Z0-9]{1,4})?$/i.test(query)
  const results = [
    ...(us ? [{ symbol: query.toUpperCase(), name: '美股研究', view: 'us' }] : []),
    ...(stocks.data ?? []).map(s => ({ symbol: s.code, name: s.name, view: twView })),
  ]
  const active = cursor < results.length ? cursor : 0
  function show() {
    setCursor(0)
    if (ref.current) ref.current.scrollTop = 0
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
    navigate(tape ? tapeLink(row.symbol, row.view === 'us' ? 'US' : 'TW', owner) + (params.get('group') === 'watch' ? '&group=watch' : '')
      : row.view === 'us' ? '/research?' + new URLSearchParams({ view: row.view, symbol: row.symbol, owner })
      : stockLink(row.view, params, owner, row.symbol))
  }
  return <>
    <button className="desk-search" type="button" aria-label="搜尋台美股" onClick={show}><Search size={16} /><span>搜尋台美股</span><kbd>/</kbd></button>
    <dialog ref={ref} className="desk-lookup" aria-label="查詢股票">
      <form onSubmit={e => { e.preventDefault(); if (results.length && ready) open(results[active]) }}>
        <Search size={18} />
        <input ref={input} aria-label="股票名稱或代碼" value={term} maxLength={40} autoComplete="off"
          placeholder="輸入台股名稱、代碼或美股代碼" onChange={e => { setTerm(e.target.value); setCursor(0) }}
          onKeyDown={e => {
            if (e.nativeEvent.isComposing || !ready || !results.length || !['ArrowDown','ArrowUp'].includes(e.key)) return
            e.preventDefault()
            const index = (active + (e.key === 'ArrowDown' ? 1 : -1) + results.length) % results.length
            setCursor(index)
            ref.current?.querySelectorAll<HTMLElement>('[data-active]')[index]?.scrollIntoView({ block: 'nearest' })
          }} />
        <button type="button" aria-label="關閉搜尋" onClick={() => ref.current?.close()}><X size={18} /></button>
      </form>
      {ready && results.map((row, index) => <button type="button" data-active={index === active} key={row.view + row.symbol} onClick={() => open(row)}>
        <strong>{row.symbol}</strong> {row.name}</button>)}
      {!tape && ready && results[active] && results[active].view !== 'us' &&
        <button type="button" onClick={() => open({ ...results[active], view: twView === 'chart' ? 'revenue' : 'chart' })}>
          <strong>{twView === 'chart' ? '基本面' : '個股判讀'} →</strong> {results[active].symbol}</button>}
      {!tape && ready && results[active] && <button type="button" aria-label="開啟選取標的的分時走勢" onClick={() => {
        ref.current?.close()
        const stock = results[active]
        navigate(tapeLink(stock.symbol, stock.view === 'us' ? 'US' : 'TW', owner))
      }}><strong>分時走勢 ↗</strong> {results[active].symbol}</button>}
      {ready && results.length > 0 && <span role="status" className="desk-search-hint">
        ↑ ↓ 選擇，Enter 開啟 {results[active].symbol} {tape ? '分時走勢' : results[active].view === 'us' ? '美股研究' : companyViews[twView]}</span>}
      {ready && query && !results.length && <p role="status">{stocks.isFetching ? '查詢中…' : stocks.isError ? '無法查詢股票。' : '找不到標的。'}</p>}
      {tape ? <small>選擇後開啟分時走勢，報價可能延遲。</small> : us && <small>開啟美股研究只帶入代碼，按下分析後才會查詢所選行情來源。</small>}
    </dialog>
  </>
}

export function DeskHeader({ theme, onTheme }: { theme: Theme; onTheme: (theme: Theme) => void }) {
  const { pathname, hash } = useLocation()
  const action = useNavigationType()
  const [params] = useSearchParams()
  const view = researchView(params)
  // Keep in-page edits, browser history and anchored links in control of their scroll.
  const page = [pathname, view, params.get('list'), params.get('candidate_industry'),
    view && Object.hasOwn(companyViews, view) ? params.get('symbol') : ''].join('|')
  const previous = useRef(page)
  useLayoutEffect(() => {
    if (action === 'PUSH' && !hash && previous.current !== page) window.scrollTo(0, 0)
    previous.current = page
  }, [action, hash, page])
  const active = pathname === '/investments' ? (view === 'history' ? 'history' : view === 'paper' || view === 'journal' ? '' : 'home')
    : pathname.startsWith('/backtests') ? 'strategy'
    : pathname !== '/research' ? '' : view === 'watchlist' ? 'watchlist'
    : view && Object.hasOwn(companyViews, view) ? 'company'
    : view === 'intraday' ? 'intraday' : view === 'candidates' ? 'picks'
    : view === 'validation' || view === 'backtest' || view === 'us-backtest' || view === 'compare' ? 'strategy' : 'explore'
  const nextTheme = theme === 'night' ? 'day' : 'night'
  const switchText = nextTheme === 'day' ? '切換至日間模式' : '切換至夜間模式'
  const { scope } = useDeskScope()
  const context = validationContext(pathname, params, scope)
  const tabs = [
    ['home', '/investments', '資產總覽'],
    ['intraday', active === 'intraday' ? '/research?' + params : context.get('symbol') ? tapeLink(context.get('symbol')!, context.get('view') === 'us-backtest' ? 'US' : 'TW',
      scope, context.get('candidate_strategy')) : '/research?view=intraday&owner=' + scope, '盤中看盤'],
    ['explore', '/research?view=market', '市場盤後'],
    ['company', companyHome(context, scope), '個股研究'],
    ['picks', '/research?view=candidates', '今日機會'],
    ['watchlist', '/research?view=watchlist' + ((active === 'intraday' && params.get('market') === 'US') ||
      (active === 'watchlist' && params.get('watch_market') === 'US') ? '&watch_market=US' : ''), '關注與決策'],
    ['strategy', '/research?' + context, '策略驗證'],
    ['history', '/investments?view=history', '股數紀錄'],
  ]
  return <header className="desk-header"><div className="desk-bar">
    <div className="desk-brand"><svg viewBox="0 0 32 26" fill="currentColor" aria-hidden="true">
      <path d="M1 23V12L8 5v18zm11 0V8l7-7v22zm11 0V12l7-7v18z" /></svg>MME</div>
    <nav aria-label="主要功能">{tabs.map(([key, to, label]) =>
      <Link key={key} to={to} aria-current={active === key ? 'page' : undefined}>{label}</Link>)}</nav>
    <div className="desk-utils">
      <SymbolSearch owner={scope} tape={active === 'intraday'} />
      <button className="desk-icon" type="button" aria-label={switchText} title={switchText} onClick={() => onTheme(nextTheme)}>
        {theme === 'night' ? <Sun size={18} /> : <Moon size={18} />}</button>
      <Link className="desk-icon" to="/settings" aria-current={pathname === '/settings' || pathname === '/setup' || (pathname === '/investments' && (view === 'paper' || view === 'journal')) ? 'page' : undefined} title="設定" aria-label="設定"><Settings size={18} /></Link>
    </div>
  </div></header>
}
