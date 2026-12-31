import { useEffect, useRef, useState } from 'react'
import { useQueries, useQuery } from '@tanstack/react-query'
import { ArrowUpRight, ChevronLeft, ChevronRight, RefreshCw } from 'lucide-react'
import { Link, useSearchParams } from 'react-router-dom'
import { api } from '../../api'
import { ScopePicker } from '../../workspace/ScopePicker'
import { useDeskPositions } from '../../workspace/scope'
import { holdingKey, rules, useHoldingInsights } from '../holdings/holdingInsights'
import { SessionChart } from './SessionChart'
import { clockTime, instrumentOf, keyOf, quotePrice, seriesQuery, sessionChange, sessionEvents, sessionStatus,
  tapeLink, type Session, type TapeMarket } from './session'
import './TradingTape.css'

const groups = ['持股', '關注'] as const
const markets = {
  TW: { name: '台股', city: '台北', zone: 'Asia/Taipei', fallback: '2330' },
  US: { name: '美股', city: '紐約', zone: 'America/New_York', fallback: 'AAPL' },
} as const
const pageSize = 4

// Allow for delayed feed arrivals after the regular close. Outside this window,
// the initial read and manual refresh remain available without background polling.
function inWindow(market: TapeMarket, now: number) {
  const { zone } = markets[market]
  const local = new Date(now * 1000)
  const day = local.toLocaleDateString('en-US', { weekday: 'short', timeZone: zone })
  const time = clockTime(now, zone)
  return day !== 'Sat' && day !== 'Sun' && (market === 'TW'
    ? time >= '09:00' && time < '14:00' : time >= '09:30' && time < '16:30')
}

function Range({ data }: { data: Session }) {
  const { bars, previous_close } = data
  const high = Math.max(...bars.map(b => b.high))
  const low = Math.min(...bars.map(b => b.low))
  const close = bars.at(-1)!.close
  const opening = bars.filter(b => b.time < data.session_start + 900)
  const ready = data.as_of >= data.session_start + 900 && new Set(opening.map(b => Math.floor(b.time / 60))).size === 15
  const ceiling = ready ? Math.max(...opening.map(b => b.high)) : null
  const floor = ready ? Math.min(...opening.map(b => b.low)) : null
  const volume = bars.reduce((sum, bar) => sum + (bar.volume ?? 0), 0)
  return <section className="tape-range">
    <h2>盤中區間</h2>
    <div className="tape-row"><b>{quotePrice(low)}</b><b>{quotePrice(high)}</b></div>
    <div className="tape-track"><span style={{ left: (low === high ? 50 : 100 * (close - low) / (high - low)) + '%' }} /></div>
    <div className="tape-row"><small>最低</small><small>最高</small></div>
    <dl>
      <dt>昨收</dt><dd>{quotePrice(previous_close)}</dd>
      <dt>{bars[0].time === data.session_start ? '開盤' : '首筆價格'}</dt><dd>{quotePrice(bars[0].open)}</dd>
      <dt>已知量（股）</dt><dd>{volume ? volume.toLocaleString('en-US') : '—'}</dd>
    </dl>
    <small>以取得的分鐘資料計算，缺漏未補值。</small>
    {ceiling != null && floor != null && <div className="tape-open">
      <h2>開盤 15 分鐘</h2>
      <dl><dt>區間上緣</dt><dd>{quotePrice(ceiling)}</dd>
        <dt>區間下緣</dt><dd>{quotePrice(floor)}</dd></dl>
      <small>{close > ceiling ? '最新價在開盤區間上方' : close < floor ? '最新價在開盤區間下方' : '最新價在開盤區間內'}</small>
    </div>}
  </section>
}

function Events({ data }: { data: Session }) {
  const rows = sessionEvents(data.bars, data.previous_close)
  const [expanded, setExpanded] = useState(false)
  return <section className="tape-events">
    <div className="tape-row"><h2>盤中異動</h2><small>{data.session_date} · {data.market === 'TW' ? '台北' : '紐約'}時間</small></div>
    {rows.length ? <ol>{rows.slice(0, expanded ? rows.length : 3).map(item =>
      <li key={item.time + item.label}>
        <time>{clockTime(item.time, data.timezone)}</time>
        <span>{item.label}</span><b>{quotePrice(item.value)}</b>
      </li>)}</ol> : <p>目前沒有觀察到新高、新低或穿越昨收。</p>}
    {rows.length > 3 && <button type="button" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
      {expanded ? '收起' : '查看全部 ' + rows.length + ' 筆'}</button>}
  </section>
}

export function TradingTape() {
  const [params, setParams] = useSearchParams()
  const { scope, positions, assets, watch } = useDeskPositions()
  const info = useHoldingInsights(assets.data?.snapshot?.imported_at)
  const raw = params.get('symbol')?.trim().toUpperCase() ?? ''
  const market: TapeMarket = params.get('market') === 'US' || (!params.has('market') && /^[A-Z]/.test(raw)) ? 'US' : 'TW'
  const { name: marketName, city, fallback } = markets[market]
  const code = (market === 'TW' ? /^\d/ : /^[A-Z]/).test(raw) ? raw : ''
  const [last, setLast] = useState<Record<string, string>>({})
  const group = params.get('group') === 'watch' ? '關注' : '持股'
  const watchParam = group === '關注' ? '&group=watch' : ''
  const rows = useRef<HTMLDivElement>(null)
  const holdings = positions.filter(({ position }) => position.currency === (market === 'TW' ? 'TWD' : 'USD'))
    .map(({ position, owner }) => instrumentOf(position.symbol, position.currency, info.insights[holdingKey(owner, position)]?.name))
  const watched = (watch.data ?? []).filter(row => (row.market === 'US') === (market === 'US'))
    .map(row => instrumentOf(row.code, row.market, row.name))
  const items = group === '持股' ? holdings : watched
  const list = [...new Map(items.map(item => [keyOf(item), item])).values()]
  const listQuery = group === '持股' ? assets : watch
  const selected = code ? instrumentOf(code, market)
    : items[0] ?? holdings[0] ?? watched[0] ?? instrumentOf(fallback, market)
  const selection = keyOf(selected)
  const pages = Math.ceil(list.length / pageSize)
  const activeIndex = list.findIndex(item => keyOf(item) === selection)
  const page = Number(params.get('tape_page'))
  const index = Number.isInteger(page) && page > 0 && page <= pages
    ? page - 1 : Math.floor(Math.max(0, activeIndex) / pageSize)
  const visible = list.slice(index * pageSize, (index + 1) * pageSize)
  useEffect(() => {
    const strip = rows.current
    if (!strip || strip.scrollWidth <= strip.clientWidth) return
    const active = strip.querySelector('[aria-current]')
    strip.scrollLeft = active ? active.getBoundingClientRect().left - strip.getBoundingClientRect().left + strip.scrollLeft : 0
  }, [index, selection, activeIndex, group])
  const emptyWatch = !code && group === '關注' && !watched.length
  const loadingList = !code && (group === '關注' ? watch.isPending : assets.isPending || watch.isPending)
  const resolved = params.get('symbol') === selected.symbol && params.get('market') === selected.market
  // A cached quote can render before the router commits the default symbol.
  // Keep the chart and polling tied to the instrument in the current address.
  const waiting = loadingList || (!emptyWatch && !resolved)
  const mine = positions.filter(({ position }) => keyOf(instrumentOf(position.symbol, position.currency)) === selection)
  const named = [...holdings, ...watched].find(row => keyOf(row) === selection && row.name && row.name !== row.symbol)
  const lookup = useQuery({
    queryKey: ['stock-search', selected.symbol], queryFn: () => api.searchStocks(selected.symbol, 10),
    enabled: !waiting && !emptyWatch && !named && selected.market === 'TW', staleTime: 60_000, retry: false,
  })
  const title = named?.name || lookup.data?.find(row => row.code === selected.symbol)?.name
  const [now, setNow] = useState(() => Math.floor(Date.now() / 1000))
  useEffect(() => {
    const tick = () => setNow(Math.floor(Date.now() / 1000))
    const timer = window.setInterval(tick, 15_000)
    document.addEventListener('visibilitychange', tick)
    return () => { window.clearInterval(timer); document.removeEventListener('visibilitychange', tick) }
  }, [])
  useEffect(() => {
    if (loadingList || emptyWatch || resolved) return
    const next = new URLSearchParams(params)
    if (!code) next.delete('candidate_strategy')
    next.set('symbol', selected.symbol)
    next.set('market', selected.market)
    setParams(next, { replace: true })
  }, [loadingList, emptyWatch, resolved, code, params, selected.symbol, selected.market, setParams])
  const symbols = [selected, ...visible.filter(item => keyOf(item) !== selection)]
  const queries = useQueries({ queries: symbols.map(item => ({
    ...seriesQuery(item), enabled: !waiting && !emptyWatch,
    refetchInterval: inWindow(item.market, now) ? 60_000 : false as const,
  })) })
  const current = queries[0]
  const data = current.data
  const change = data && sessionChange(data)
  const next = new URLSearchParams({ view: selected.market === 'TW' ? 'chart' : 'us', owner: scope, symbol: selected.symbol })
  const rule = code ? params.get('candidate_strategy') : null
  function marketUrl(tab: TapeMarket) {
    if (tab === market) return '/research?' + params
    return last[scope + group + tab] ?? '/research?' + new URLSearchParams({ view: 'intraday', market: tab, owner: scope }) + watchParam
  }
  function switchGroup(value: typeof groups[number]) {
    if (group === value) return
    const target = new URLSearchParams({ view: 'intraday', market, owner: scope })
    if (value === '關注') target.set('group', 'watch')
    if ((value === '關注' ? watched : holdings).some(item => keyOf(item) === selection)) {
      target.set('symbol', selected.symbol)
      if (rule) target.set('candidate_strategy', rule)
    }
    setParams(target)
  }
  function setPage(pageIndex: number) {
    const target = new URLSearchParams(params)
    target.set('tape_page', String(pageIndex + 1))
    setParams(target, { replace: true })
  }
  if (rule) next.set('candidate_strategy', rule)
  return <div className="tape">
    <aside className="tape-list">
      <div className="tape-row tape-account">
        <nav className="tape-market" aria-label="看盤市場">
          {(['TW', 'US'] as const).map(tab => <Link key={tab} to={marketUrl(tab)}
            aria-current={market === tab ? 'page' : undefined} onClick={() => {
              if (tab === market) return
              setLast({ ...last, [scope + group + market]: marketUrl(market) })
            }}>{markets[tab].name}</Link>)}
        </nav>
        <ScopePicker />
      </div>
      <div role="group" className="tape-groups" aria-label="看盤清單">
        {groups.map(value => <button type="button" key={value} aria-pressed={group === value}
          onClick={() => switchGroup(value)}>{value}</button>)}
      </div>
      {listQuery.isPending ? <p role="status">讀取清單中…</p> : listQuery.isError ?
        <button type="button" onClick={() => void listQuery.refetch()}>清單暫時無法載入，重試</button>
        : !list.length && <p>目前沒有{marketName}{group}。可用上方搜尋開啟走勢。</p>}
      <div className="tape-rows" ref={rows}>
        {visible.map(row => {
          const q = queries[symbols.findIndex(item => keyOf(row) === keyOf(item))]
          const d = q.data
          const ch = d && sessionChange(d)
          const active = keyOf(row) === selection
          const late = d && inWindow(market, now) && now - d.as_of >= 180
          const quoteTime = d && clockTime(d.as_of, d.timezone)
          return <Link key={keyOf(row)} className="tape-row" to={tapeLink(row.symbol, row.market, scope, active ? rule : null) + watchParam}
            title={d && [d.source, d.session_date, quoteTime, city + '時間'].join(' ')}
            aria-current={active ? 'true' : undefined}>
            <span><b>{row.symbol}</b><small className={late ? 'tape-late' : undefined}>
              {late ? (now > d.session_end + 1800 ? d.session_date.slice(5) : '截至 ' + quoteTime) :
                row.name && row.name !== row.symbol ? row.name : marketName}</small></span>
            <span><b>{quotePrice(d?.bars.at(-1)?.close)}</b><small className={ch?.direction}>
              {q.isError || d?.warning ? '更新失敗' : q.isPending ? '讀取中' : ch?.pct ?? '—'}</small></span>
          </Link>
        })}
      </div>
      {pages > 1 && <div className="tape-row tape-pager">
        <button type="button" disabled={!index} aria-label="上一頁標的" onClick={() => setPage(index - 1)}><ChevronLeft size={16} /></button>
        <small>{index + 1} / {pages}</small>
        <button type="button" disabled={index + 1 >= pages} aria-label="下一頁標的" onClick={() => setPage(index + 1)}><ChevronRight size={16} /></button>
      </div>}
      <small className="tape-hint">清單顯示{marketName}最近交易日的價格與漲跌，報價可能延遲。按 / 搜尋。</small>
    </aside>
    {waiting ? <p role="status">讀取分時走勢中…</p> : emptyWatch ?
      <Link to={'/research?view=watchlist&owner=' + scope + '&watch_market=' + market}>管理關注清單 →</Link> : <>
    <section className="tape-main" aria-label="分時行情">
      <header>
        <div className="tape-row">
          <div className="tape-name"><h1>{selected.symbol}{title && ' ' + title}</h1><span>{selected.market === 'US' ? '美股 · USD' : '台股 · TWD'}</span></div>
          <button type="button" aria-label="重新讀取" disabled={current.isFetching} onClick={() => void current.refetch()}>
            <RefreshCw size={15} /> {current.isFetching ? '讀取中' : '重新讀取'}</button>
        </div>
        {data && <>
          <div className="tape-price"><strong>{quotePrice(data.bars.at(-1)?.close)}</strong>
            {change && <b className={change.direction}>{change.amount}（{change.pct}）</b>}
          </div>
          <div className="tape-stamp">
            <b>{data.warning || current.isError || current.isPaused ? '上次取得的行情' : sessionStatus(data, now)}</b>
            <span>{data.session_date} {clockTime(data.as_of, data.timezone)} {city}時間</span>
            <span>{data.source} · {data.provider_symbol}</span>
            {data.source === 'Yahoo Finance' && data.market === 'TW' && inWindow('TW', now) &&
              <span className="tape-late">備援行情</span>}
          </div>
        </>}
      </header>
      {!data && current.isPending && <p role="status">讀取分時走勢中…</p>}
      {(current.isError || data?.warning || current.isPaused) && <p className="tape-error" role="alert">
        {current.isPaused ? '目前離線。' : data?.warning || (market === 'TW' ? 'Yahoo 股市及 Yahoo Finance' : 'Yahoo Finance') + ' 暫時無法提供這檔股票的分時走勢。'}
        {!data && current.error?.message && ' ' + current.error.message}
        {data && !data.warning && ' 目前保留上次取得的資料。'}
      </p>}
      {data && <>
        <SessionChart data={data} />
        <div className="tape-row tape-meta">
          <small>{inWindow(data.market, now) ? '看盤時每分鐘檢查更新' : '非自動更新時段'} · 上次取得 {clockTime(data.fetched_at, data.timezone)} {city}時間</small>
          <Link to={'/research?' + next}>日線與判讀 <ArrowUpRight size={14} /></Link>
        </div>
        <Events key={selection + data.session_date} data={data} />
      </>}
    </section>
    <aside className="tape-right">
      {data && <Range data={data} />}
      <section>
        <h2>持有計畫</h2>
        {assets.isPending ? <p>核對持股中…</p> : assets.isError || !assets.data?.snapshot ? <p>目前無法核對持股。</p>
          : !mine.length && <p>這個帳戶沒有持有 {selected.symbol}。</p>}
        {mine.map(({ position, owner }) => {
          const reading = info.insights[holdingKey(owner, position)]
          const plan = reading?.plan
          const detail = new URLSearchParams({ owner: scope, detail: position.currency + ':' + position.symbol })
          if (scope === 'both') detail.set('account', owner)
          return <div key={owner} className="tape-plan">
            <div className="tape-row"><b>{owner}</b><span>{position.shares.toLocaleString('en-US', { maximumFractionDigits: 8 })} 股</span></div>
            {info.failed ? <p>無法確認計畫。</p> : info.loading ? <p>讀取中…</p> : <>
              <p>{plan?.thesis || reading?.reason || '尚未填寫持有理由'}</p>
              <small>{plan?.exit_rule ? '收盤核對 · ' + rules[plan.exit_rule] : '未設定退出規則'}</small>
            </>}
            <Link to={'/investments?' + detail}>查看持股與計畫 ↗</Link>
          </div>
        })}
        <small>分時異動僅供觀察，收盤後再核對退出條件。</small>
      </section>
      {!data && <Link to={'/research?' + next}>查看日線與判讀 ↗</Link>}
    </aside>
    </>}
  </div>
}
