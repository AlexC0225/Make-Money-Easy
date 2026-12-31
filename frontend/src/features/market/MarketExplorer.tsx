import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useRef, type ReactNode } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api } from '../../api'
import { formatNumber, formatPercent } from '../../shared/format'
import { useSession } from '../../shared/session/session'
import { useDeskPositions, useDeskScope } from '../../workspace/scope'
import { ScopePicker } from '../../workspace/ScopePicker'
import { coverageRules, useCoverage, useMarketEvents, type Coverage, type CoverageStock } from './coverage'
import { clearResearchStock, companyFilterCode, stockLink } from '../strategies/researchStrategy'
import { ResearchSearch } from './ResearchSearch'
import './MarketExplorer.css'

const chart = (code: string, owner: string) => '/research?' + new URLSearchParams({ view: 'chart', symbol: code, owner })
const industryUrl = (view: 'industry' | 'coverage', industry: string, owner: string) =>
  '/research?' + new URLSearchParams({ view, industry, owner })
const ruleNames = (keys: string[]) => keys.map(key => coverageRules[key] ?? key).join('、')
const stamp = (value: string) => new Date(value).toLocaleString('zh-TW', {
  timeZone: 'Asia/Taipei', hour12: false, month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit',
})

function Change({ value }: { value: number | null }) {
  return value == null ? <span className="mx-dim">—</span>
    : <span className={value > 0 ? 'mx-up' : value < 0 ? 'mx-down' : ''}>{value > 0 && '+'}{formatPercent(value)}</span>
}

function Explorer({ title, query, action, children }: {
  title: string
  query: ReturnType<typeof useCoverage> | ReturnType<typeof useMarketEvents>
  action?: ReactNode
  children: ReactNode
}) {
  return <section className="mx-page">
    <div className="mx-heading">
      <h1>{title}</h1>
      {action}
      <button type="button" disabled={query.isFetching} onClick={() => void query.refetch()}>
        {query.isFetching ? '讀取中…' : query.isError ? '重試' : '重新讀取'}
      </button>
    </div>
    {query.isPending && <p role="status">正在核對{title}…</p>}
    {query.isError && <p role="alert">{title}讀取失敗。{query.data && '以下保留上次成功讀取的資料。'}</p>}
    {query.data?.warning && <p role="status" className="mx-warning">{query.data.warning}</p>}
    {children}
  </section>
}

function useFilters() {
  const [params, setParams] = useSearchParams()
  const search = params.get('symbol') ?? params.get('q') ?? ''
  const term = search.trim().toLocaleLowerCase()
  const matches = (...fields: string[]) => fields.some(value => value.toLocaleLowerCase().includes(term))
  function update(values: Record<string, string>) {
    const next = new URLSearchParams(params)
    next.delete('page')
    if (values.symbol === '') clearResearchStock(next)
    for (const [field, value] of Object.entries(values)) {
      if (value) next.set(field, value)
      else next.delete(field)
    }
    setParams(next, { replace: true })
  }
  return { params, search, matches, update }
}

function PageRows<T>({ items, render, size = 30 }: {
  items: T[]
  render: (visible: T[]) => ReactNode
  size?: number
}) {
  const { params, update } = useFilters()
  const firstPager = useRef<HTMLDivElement>(null)
  const pages = Math.ceil(items.length / size)
  const page = Math.min(pages, Math.max(1, Number.parseInt(params.get('page') ?? '', 10) || 1))
  if (!items.length) return <p className="mx-empty">目前沒有符合篩選條件的紀錄。</p>
  function turn(next: number) {
    update({ page: String(next) })
    const top = firstPager.current
    if (top && top.getBoundingClientRect().top < 0) {
      top.focus({ preventScroll: true })
      top.scrollIntoView({ block: 'start' })
    }
  }
  const controls = (first: boolean) => pages > 1 && <div className="mx-pager"
    ref={first ? firstPager : undefined} tabIndex={-1} role="group" aria-label="切換結果頁">
    <button type="button" disabled={page === 1} onClick={() => turn(page - 1)}>上一頁</button>
    <select aria-label="頁碼" value={page} onChange={event => turn(Number(event.target.value))}>
      {Array.from({ length: pages }, (_, i) => <option key={i} value={i + 1}>{i + 1} / {pages}</option>)}
    </select>
    <button type="button" disabled={page === pages} onClick={() => turn(page + 1)}>下一頁</button>
  </div>
  return <>{controls(true)}{render(items.slice((page - 1) * size, page * size))}{controls(false)}</>
}

export function IndustryExplorer() {
  const query = useCoverage()
  const { scope } = useDeskScope()
  const { params, search, matches, update } = useFilters()
  const data = query.data
  const requested = params.get('industry') ?? params.get('candidate_industry')
  const selected = requested ? data?.industries.find(group => group.industry === requested) : data?.industries[0]
  const members = data?.stocks.filter(stock => stock.listed && stock.industry === selected?.industry)
    .sort((a, b) => (b.change_pct ?? -Infinity) - (a.change_pct ?? -Infinity)) ?? []
  const filtered = members.filter(stock => matches(stock.code, stock.name))
  return <Explorer title="產業強弱" query={query}>
    {data && <>
      <p>{data.as_of ?? '未確認收盤日'} · 相較 {data.previous ?? '—'} · 可比較的上市普通股 {formatNumber(data.compared)} 檔</p>
      <div className="mx-stats">
        <span>上漲<strong className="mx-up">{formatNumber(data.up)}</strong></span>
        <span>平盤<strong>{formatNumber(data.flat)}</strong></span>
        <span>下跌<strong className="mx-down">{formatNumber(data.down)}</strong></span>
        <span>樣本成交額<strong>{data.turnover == null ? '—' : formatNumber(Math.round(data.turnover / 1e8)) + ' 億'}</strong></span>
      </div>
      <div className="mx-split">
        <div>
          <p>按單日漲跌幅中位數排序。點選產業可查看上市普通股，含未符合策略或缺資料的股票。</p>
          <div className="mx-scroll" tabIndex={0} role="region" aria-label="產業排行">
            <table className="mx-table">
              <thead><tr><th>產業</th><th>中位數</th><th>上漲 / 可比</th><th>符合策略</th></tr></thead>
              <tbody>{data.industries.map(group => <tr key={group.industry} className={selected === group ? 'mx-selected' : ''}>
                <td><Link aria-current={selected === group ? 'true' : undefined} to={industryUrl('industry', group.industry, scope)}
                  onClick={() => {
                    if (window.matchMedia('(max-width: 880px)').matches) document.getElementById('mx-members')?.scrollIntoView()
                  }}>{group.industry}</Link></td>
                <td><Change value={group.median_return} /></td>
                <td>{group.compared > 0 ? <>
                  <meter aria-hidden="true" min={0} max={group.compared} value={group.up} />{group.up} / {group.compared}
                </> : '—'}</td>
                <td>{data.warning ? '—' : group.matched}</td>
              </tr>)}</tbody>
            </table>
          </div>
        </div>
        <aside id="mx-members">
          {selected ? <>
            <div className="mx-heading">
              <h2>{selected.industry}</h2>
              <Link to={industryUrl('coverage', selected.industry, scope)}>查看全部主檔 {selected.total} 檔</Link>
            </div>
            <p aria-live="polite">上市普通股 {selected.listed} 檔{!data.warning &&
              <> · 納入選股 {selected.selection_eligible} 檔 · 符合策略 {selected.matched} 檔</>}</p>
            <div className="mx-filters">
              <ResearchSearch placeholder="成分股代碼或名稱" value={search}
                onChange={q => update({ symbol: '', q })} />
              <small>顯示 {filtered.length} 檔</small>
            </div>
            {!data.warning && !selected.matched && <p className="mx-empty">這個產業目前沒有符合選股條件的股票。</p>}
            <PageRows items={filtered} size={16} render={rows => <div>{rows.map(stock =>
              <div className="mx-member" key={stock.code}>
                <Link to={chart(stock.code, scope)}>{stock.code} {stock.name}</Link>
                <Change value={stock.change_pct} />
                <small>{stock.matched_strategies.length ? ruleNames(stock.matched_strategies)
                  : stock.selection_eligible ? '未觸發' : stock.eligible ? '未達流動性門檻' : stock.reason}</small>
              </div>)}</div>} />
          </> : <p>找不到指定的產業，請從產業排行中選取。</p>}
        </aside>
      </div>
      <p className="mx-footnote">通過選股門檻且符合任一進場條件即計入，同一檔只算一次。這裡列出所有名次，含個人已排除的標的。{data.notice} {data.source}</p>
    </>}
  </Explorer>
}

const states = [
  ['collected', '曾收日線'], ['missing', '尚無日線'], ['partial', '日線待補'],
  ['eligible', '可判讀'], ['selection', '納入選股'], ['matched', '符合策略'],
]

function inScope(row: CoverageStock, status: string, rule: string) {
  const rules = status === 'selection' ? row.selection_strategies : status === 'matched' ? row.matched_strategies : row.strategies
  if (rule && !rules.includes(rule)) return false
  switch (status) {
    case 'collected': return row.history_days > 0
    case 'missing': return !row.history_days
    case 'partial': return row.history_days > 0 && !row.eligible
    case 'eligible': return row.eligible
    case 'selection': return row.selection_eligible
    case 'matched': return row.matched_strategies.length > 0
    default: return true
  }
}

function CoverageTable({ data, rows }: { data: Coverage; rows: CoverageStock[] }) {
  const { scope } = useDeskScope()
  const maxDays = Math.max(...Object.values(data.strategy_requirements))
  return <table className="mx-table mx-coverage">
    <thead><tr><th>標的</th><th>最近日線</th><th>連續日數</th><th>可用範圍與原因</th></tr></thead>
    <tbody>{rows.map(stock => <tr key={stock.code}>
      <td><Link to={chart(stock.code, scope)}>{stock.code} {stock.name}</Link>
        <small>{stock.market === 'TSEC' ? '上市' : stock.market === 'OTC' ? '上櫃' : stock.market} {stock.instrument_type} · {stock.industry}</small>
      </td>
      <td><span className="mx-mobile" aria-hidden="true">日線 </span>{stock.latest_date ?? '—'}
        <small>共 {formatNumber(stock.history_days)} 筆</small></td>
      <td><span className="mx-mobile" aria-hidden="true">連續日數 </span>{stock.valid_days}{stock.valid_days === maxDays && '+'}</td>
      <td><details>
        <summary>{stock.eligible ? stock.strategies.length === Object.keys(data.strategy_requirements).length
          ? '全部三套' : ruleNames(stock.strategies) : stock.history_days ? '暫無法判讀' : '尚無日線'}</summary>
        {stock.first_date && <p>收錄起日 {stock.first_date}</p>}
        <p>{stock.reason}</p>
        {stock.selection_reason !== stock.reason && <p>{stock.selection_reason}</p>}
        {stock.selection_eligible && <p>{stock.matched_strategies.length
          ? '符合 ' + ruleNames(stock.matched_strategies) : '未觸發進場條件。'}</p>}
      </details></td>
    </tr>)}</tbody>
  </table>
}

export function CoverageExplorer() {
  const query = useCoverage()
  const { scope } = useDeskScope()
  const { params, search, matches, update } = useFilters()
  const data = query.data
  const industry = params.get('industry') ?? ''
  const status = params.get('status') ?? ''
  const rule = params.get('rule') ?? ''
  const rows = data?.stocks.filter(row => (!industry || row.industry === industry)
    && matches(row.code, row.name, row.industry) && inScope(row, status, rule)) ?? []
  const matched = rows.filter(row => rule ? row.matched_strategies.includes(rule) : row.matched_strategies.length).length
  return <Explorer title="資料範圍" query={query}>
    {data && <>
      <div className="mx-stats" aria-label="全市場資料範圍">
        <span>全部主檔<strong>{formatNumber(data.total)}</strong></span>
        <span>曾收日線<strong>{formatNumber(data.collected)}</strong></span>
        <span>可判讀至少一套策略<strong>{formatNumber(data.eligible)}</strong></span>
        <span>納入選股<strong>{formatNumber(data.selection_eligible)}</strong></span>
      </div>
      <p>{data.expected && '截至 ' + data.expected + '，'}連續有效日數含判讀當日。實際回測另依指定期間檢查。展開各列可看原因。</p>
      <details className="mx-criteria">
        <summary>查看策略所需天數與選股門檻</summary>
        <p>{data.notice}</p>
        {Object.entries(data.strategy_requirements).sort((a, b) => a[1] - b[1]).map(([key, days]) =>
          <div key={key}>{coverageRules[key]} · {days} 天 · 可判讀 {data.strategy_counts[key]} 檔 · 納入選股 {data.selection_counts[key]} 檔</div>)}
        <p>{data.source}</p>
      </details>
      <div className="mx-filters">
        <ResearchSearch placeholder="股票代碼、名稱或產業" value={search}
          onChange={q => update({ symbol: '', q })} />
        <select aria-label="產業" value={industry} onChange={e => update({ industry: e.target.value })}>
          <option value="">全部產業</option>
          {data.industries.map(group => <option key={group.industry}>{group.industry}</option>)}
        </select>
        <select aria-label="資料狀態" value={status} onChange={e => update({ status: e.target.value })}>
          <option value="">全部狀態</option>
          {states.map(([key, label]) => <option key={key} value={key}>{label}</option>)}
        </select>
        <select aria-label="可用策略" value={rule} onChange={e => update({ rule: e.target.value })}>
          <option value="">不限策略</option>
          {Object.entries(coverageRules).map(([key, label]) => <option value={key} key={key}>{label}</option>)}
        </select>
        {(search || industry || status || rule) && <button type="button"
          onClick={() => update({ q: '', symbol: '', status: '', industry: '', rule: '' })}>清除篩選</button>}
      </div>
      <div className="mx-heading"><strong aria-live="polite">篩選結果 {formatNumber(rows.length)} 檔</strong>
        {(industry || search || status || rule) && !data.warning && <small>
          可判讀 {rows.filter(row => row.eligible).length} 檔 · 符合策略 {matched} 檔
        </small>}
        {industry && <Link to={industryUrl('industry', industry, scope)}>查看{industry}強弱</Link>}
      </div>
      <PageRows items={rows} render={visible => <CoverageTable data={data} rows={visible} />} />
    </>}
  </Explorer>
}

export function EventInbox() {
  const query = useMarketEvents()
  const { scope, held, watching, assets, watch } = useDeskPositions()
  const { user } = useSession()
  const cache = useQueryClient()
  const add = useMutation({
    mutationFn: (code: string) => api.addWatchlist(user!.id, code),
    onSuccess: () => Promise.all(['watchlist', 'daily-selection', 'research-exclusions'].map(key =>
      cache.invalidateQueries({ queryKey: [key, user?.id] }))),
  })
  const { params, search, matches, update } = useFilters()
  const symbol = params.get('candidate_code') || params.get('symbol')
  const code = symbol || companyFilterCode(params)
  const personal = !symbol && params.get('personal') !== '0'
  const category = params.get('category') ?? ''
  const data = query.data
  const waiting = personal && (assets.isPending || watch.isPending)
  const rows = data?.rows.filter(item => (!personal || held.has(item.symbol) || watching.has(item.symbol))
    && (!category || item.category === category)
    && (code ? item.symbol === code : matches(item.symbol, item.name, item.subject))) ?? []
  return <Explorer title={symbol ? symbol + ' 公司事件' : '公司事件'} query={query} action={!symbol && <ScopePicker />}>
    {data && <>
      <p>{data.start_date} 至 {data.end_date} · 台灣時間 · <a href={data.source} target="_blank" rel="noreferrer">證交所最新日報 ↗</a></p>
      <div className="mx-filters">
        {!symbol && <button type="button" aria-pressed={personal} onClick={() => update({ personal: '1' })}>持股與關注</button>}
        <button type="button" aria-pressed={!personal && !symbol} onClick={() => update({
          personal: '0', symbol: '', q: '', category: '',
        })}>全部公告</button>
        <ResearchSearch placeholder="代碼、公司或公告主旨" value={symbol || search}
          onChange={q => update({ symbol: '', personal: personal ? '1' : '0', q })} />
        <select aria-label="事件分類" value={category} onChange={e => update({ category: e.target.value })}>
          <option value="">全部分類</option>
          {[...new Set(data.rows.map(item => item.category))].map(label => <option key={label}>{label}</option>)}
        </select>
        {((!symbol && search) || category) && <button type="button" onClick={() => update({ q: '', symbol: '', category: '', personal: personal ? '1' : '0' })}>清除篩選</button>}
      </div>
      {personal && !waiting && !assets.data?.snapshot && <p className="mx-warning">尚無可用持股資料，目前僅能比對關注清單。</p>}
      {personal && assets.data?.stale && <p className="mx-warning">資產資料待更新，持股比對採上次匯入的快照。</p>}
      {watch.isError && <p role="alert">關注清單讀取失敗，可能缺少關注公司的公告。 <button type="button"
        disabled={watch.isFetching} onClick={() => void watch.refetch()}>重試關注清單</button></p>}
      {waiting ? <p role="status">正在比對持股與關注清單…</p> : <>
        <p aria-live="polite">顯示 {rows.length} 則，共收錄 {data.rows.length} 則。依發言時間由新到舊排列。</p>
        {!rows.length && personal && <button type="button" onClick={() => update({ q: '', symbol: '', category: '', personal: '0' })}>查看全部公告</button>}
        {!rows.length && symbol && !personal && !category
          ? <p className="mx-empty">這段期間收錄的上市公司公告中，沒有 {symbol} 的紀錄。</p>
          : <PageRows items={rows} size={20} render={visible => <div>
          {visible.map(item => <details key={item.symbol + item.announced_at + item.subject} className="mx-event">
            <summary>
              <time dateTime={item.announced_at}>{stamp(item.announced_at)}</time>
              <strong>{item.symbol} {item.name}</strong>
              <small>{[held.has(item.symbol) && '持股', watching.has(item.symbol) && '關注', item.category].filter(Boolean).join(' · ')}</small>
              <span>{item.subject}</span>
            </summary>
            <p tabIndex={0} role="region" aria-label="公告全文">{item.description || '本則公告未提供說明。'}</p>
            <small>{item.origin === 'archive' ? '本機存檔' : '證交所最新日報'} · 出表 {item.published} · 取得 {stamp(item.fetched_at)}</small>
            <div className="mx-filters">
              <Link to={stockLink('chart', params, scope, item.symbol)}>看個股</Link>
              <Link to={stockLink('revenue', params, scope, item.symbol)}>檢視月營收</Link>
              {watching.has(item.symbol) ? <Link to="/research?view=watchlist">已關注</Link> :
                <button type="button" disabled={!watch.isSuccess || add.isPending} onClick={() => add.mutate(item.symbol)}>
                  {add.isPending && add.variables === item.symbol ? '加入中…' : '加入關注'}</button>}
            </div>
            {add.isError && add.variables === item.symbol && <p role="alert">{add.error.message}</p>}
          </details>)}
        </div>} />}
      </>}
      <p className="mx-footnote">{data.notice} {data.archive_days?.length > 0 && '存檔出表日 ' + data.archive_days.join('、')}</p>
    </>}
  </Explorer>
}
