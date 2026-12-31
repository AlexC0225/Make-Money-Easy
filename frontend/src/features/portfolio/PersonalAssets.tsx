import { Link, useSearchParams } from 'react-router-dom'
import { AlertTriangle, ChevronDown, ChevronRight, Clock3, Info, ListFilter, RefreshCw, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { isApiError } from '../../api/client'
import { needsAttention, statusText, useHoldingChecks, type HoldingCheck } from '../holdings/holdingChecks'
import { Attention } from './Attention'
import { useAccountAssets } from '../holdings/holdingResearch'
import { useAssetScope, type AssetScope } from './assetScope'
import { formatPercent } from '../../shared/format'
import { useSession } from '../../shared/session/session'
import type { AssetOwner, AssetPosition, AssetSummary, Currency, PersonalAssetsResponse } from './assetTypes'
import { AllocationMap } from './AllocationMap'
import { AssetImport } from './AssetImport'
import { HoldingDetails, holdingKey, useHoldingInsights } from '../holdings/HoldingDetails'
import './PersonalAssets.css'

type Snapshot = NonNullable<PersonalAssetsResponse['snapshot']>
type Insight = ReturnType<typeof useHoldingInsights>['insights'][string]
type Sort = 'value_twd' | 'shares'
type Market = 'all' | Currency

const owners = ['CCC', 'YA'] as const
const scopes: AssetScope[] = [...owners, 'both']
const markets: Record<Market, string> = { all: '全部', TWD: '台股', USD: '美股' }
const quantity = new Intl.NumberFormat('zh-TW', { maximumFractionDigits: 20 })
const amount = new Intl.NumberFormat('zh-TW', { maximumFractionDigits: 2 })
const price = new Intl.NumberFormat('zh-TW', { minimumFractionDigits: 2, maximumFractionDigits: 20 })
const taipei = new Intl.DateTimeFormat('zh-TW', {
  timeZone: 'Asia/Taipei', year: 'numeric', month: '2-digit', day: '2-digit',
  hourCycle: 'h23', hour: '2-digit', minute: '2-digit',
})

function timestamp(value: string | null) {
  if (!value || !Number.isFinite(Date.parse(value))) return '未提供'
  return <time dateTime={value}>{taipei.format(new Date(value))}</time>
}

function money(value: number) {
  return Math.abs(value) < 0.01 ? quantity.format(value) : amount.format(value)
}

function percent(value: number | null) {
  if (value === null) return '—'
  return value > 0 && value < 0.0001 ? '<0.01%' : formatPercent(value)
}

// Store just the view settings. A research round trip never persists account data.
function useViewSetting<T extends string>(key: string, choices: readonly T[]) {
  const storageKey = 'mme-holdings-' + key
  const [current, setCurrent] = useState<T>(() => {
    try {
      const saved = sessionStorage.getItem(storageKey)
      return choices.find(choice => choice === saved) ?? choices[0]
    } catch { return choices[0] }
  })
  return [current, (next: T) => {
    setCurrent(next)
    try { sessionStorage.setItem(storageKey, next) } catch { /* Storage may be disabled. */ }
  }] as const
}

function Balance({ summary, paired = false, folded, toggle }: {
  summary: AssetSummary; paired?: boolean; folded?: boolean; toggle?: () => void
}) {
  const { total_twd: total, cash } = summary
  const allocations = [
    { kind: 'TWD', name: '台股', value: summary.tw_stocks_twd },
    { kind: 'USD', name: '美股', value: summary.us_stocks_twd },
    { kind: 'cash', name: '現金', value: summary.cash_twd },
  ]
  return <section className="pa-balance" aria-label={summary.owner + ' 資產配置'}>
    <div className="pa-line">
      <div>
        <div className="pa-kicker">{paired && summary.owner + ' '}總資產</div>
        <div className="pa-gross"><strong className="pa-total">{money(total)}</strong> TWD</div>
      </div>
      {toggle && <button type="button" className="pa-fold" onClick={toggle} aria-expanded={!folded}>
        {folded ? '展開' : '收合'}配置圖 <ChevronDown size={15} aria-hidden="true" />
      </button>}
    </div>
    {paired && total > 0 && summary.cash_twd >= 0 && <div className="pa-meter" aria-hidden="true">
      {allocations.map(part => part.value > 0 && <i key={part.kind} className={'pa-' + part.kind} style={{ flexGrow: part.value }} />)}
    </div>}
    <dl className="pa-allocation">
      {allocations.map(part => <div key={part.kind}>
        <dt><i className={'pa-' + part.kind} aria-hidden="true" />{part.name}</dt>
        <dd>{money(part.value)}</dd><dd>{percent(total > 0 ? part.value / total : null)}</dd>
      </div>)}
    </dl>
    <div className="pa-cash-line">
      <span>台幣現金 <strong>{money(cash.TWD)}</strong></span>
      <span>美元現金 <strong>{money(cash.USD)}</strong></span>
    </div>
  </section>
}

function Status({ insight }: { insight?: HoldingCheck }) {
  const warning = insight?.exit_status === 'triggered' || insight?.items.some(item => item.kind === 'price')
  const unknown = !warning && (!insight?.level || insight.level === 'unknown')
  return <span className={warning ? 'pa-alert' : unknown ? 'pa-unknown' : ''}>
    {warning ? <AlertTriangle size={15} aria-hidden="true" /> : unknown && <Clock3 size={15} aria-hidden="true" />}
    {statusText(insight)}
  </span>
}

function SortHeading({ label, field, sort, desc, onSort }: {
  label: string; field: Sort; sort: Sort; desc: boolean; onSort: (field: Sort) => void
}) {
  return <th scope="col" className={field === 'shares' ? 'pa-desktop pa-r' : 'pa-r'}
    aria-sort={field === sort ? desc ? 'descending' : 'ascending' : 'none'}>
    <button type="button" onClick={() => onSort(field)}>
      {label}{field === sort && <span aria-hidden="true">{desc ? ' ↓' : ' ↑'}</span>}
    </button>
  </th>
}

function PositionName({ position, name }: { position: AssetPosition; name?: string }) {
  const { symbol, currency } = position
  return <span className="pa-symbol">
    <i className={'pa-' + currency} aria-hidden="true" />
    <span>
      {name ? <b>{name}</b> : <><b className="pa-desktop">{markets[currency]}</b><b className="pa-mobile">{symbol}</b></>}
      <small className="pa-mobile">{name && symbol + ' · '}{quantity.format(position.shares)} 股</small>
    </span>
  </span>
}

function ComparedPositions({ snapshot, market, shared, insights, checks, open }: {
  snapshot: Snapshot; market: Market; shared: boolean; insights: Record<string, Insight>
  checks: Record<string, HoldingCheck>
  open: (owner: AssetOwner, position: AssetPosition) => void
}) {
  const { summaries } = snapshot
  const key = (p: AssetPosition) => p.currency + '/' + p.symbol
  const positions = {
    CCC: new Map(summaries.CCC.positions.map(p => [key(p), p])),
    YA: new Map(summaries.YA.positions.map(p => [key(p), p])),
  }
  const keys = [...new Set([...positions.CCC.keys(), ...positions.YA.keys()])].filter(id =>
    (market === 'all' || id.startsWith(market + '/')) && (!shared || (positions.CCC.has(id) && positions.YA.has(id))))
  if (!keys.length) return <p className="pa-empty" role="status">沒有符合這組篩選條件的持股。</p>
  return <table className="pa-compared" aria-label="持股明細">
    <thead><tr><th scope="col">標的</th>{owners.map(owner =>
      <th scope="col" className="pa-r" key={owner}>{owner} · 股數與比重</th>)}</tr></thead>
    <tbody>{keys.map(id => {
      const p = positions.CCC.get(id) ?? positions.YA.get(id)!
      const name = insights[holdingKey(p.owners[0], p)]?.name
      return <tr key={id}>
        <td><span className="pa-symbol"><i className={'pa-' + p.currency} aria-hidden="true" />
          <span><b>{name || p.symbol}</b><small>{name ? p.symbol : markets[p.currency]}</small></span>
        </span></td>
        {owners.map(owner => {
          const current = positions[owner].get(id)
          const reason = current && insights[holdingKey(owner, current)]?.reason
          return <td key={owner} className="pa-r" data-label={owner}>
            {current ? <button type="button" className="pa-compare-open" onClick={() => open(owner, current)}
              aria-label={owner + ' ' + p.symbol + ' 持股明細'}>
              <span>{quantity.format(current.shares)} 股</span>
              <strong>{percent(summaries[owner].total_twd > 0 ? current.weight : null)}</strong>
              <small>NT$ {money(current.value_twd)}
                {reason && <span className="pa-compare-reason">{reason}</span>}
              </small>
              <small>{statusText(checks[holdingKey(owner, current)])}</small>
            </button> : <span className="pa-note">未持有</span>}
          </td>
        })}
      </tr>
    })}</tbody>
  </table>
}
function AssetOverview({ snapshot, scope }: { snapshot: Snapshot; scope: AssetScope }) {
  const query = useHoldingChecks(snapshot.imported_at)
  const { insights } = useHoldingInsights(snapshot.imported_at)
  const [market, setMarket] = useViewSetting<Market>('market', ['all', 'TWD', 'USD'])
  const [attention, setAttention] = useViewSetting('attention', ['all', 'review'] as const)
  const [shared, setShared] = useViewSetting('shared', ['all', 'common'] as const)
  const [fold, setFold] = useViewSetting('map', ['open', 'closed'] as const)
  const [sort, setSort] = useViewSetting<Sort>('sort', ['value_twd', 'shares'])
  const [direction, setDirection] = useViewSetting('direction', ['desc', 'asc'] as const)
  const [active, setActive] = useState<string | null>(null)
  const [params, setParams] = useSearchParams()
  const cashDialog = useRef<HTMLDialogElement>(null)
  const opener = useRef<HTMLElement | null>(null)
  const summary = scope !== 'both' ? snapshot.summaries[scope] : null
  const owner = scope === 'both' ? owners.find(o => o === params.get('account')) : scope
  const detail = owner && snapshot.summaries[owner].positions.find(
    p => p.currency + ':' + p.symbol === params.get('detail'))
  useEffect(() => {
    // Wait until the drawer has unmounted, including the modal plan editor.
    // A frame scheduled by the click handler can run before the route commits.
    if (detail) return
    const trigger = opener.current
    opener.current = null
    if (!trigger?.isConnected) return
    if (document.activeElement === document.body) trigger.focus()
    // Native dialog focus restoration can leave the row below a narrow viewport.
    if (trigger.matches(':focus-visible')) trigger.scrollIntoView({ block: 'nearest', inline: 'nearest' })
  }, [detail])
  function select(owner?: AssetOwner, p?: AssetPosition, edit = false) {
    setActive(null)
    const next = new URLSearchParams(params)
    for (const name of ['account', 'detail', 'edit']) next.delete(name)
    if (owner && p) {
      const trigger = document.activeElement
      if (trigger instanceof HTMLElement && trigger.closest('.personal-assets') && !trigger.closest('dialog')) {
        opener.current = trigger
      }
      if (scope === 'both') next.set('account', owner)
      next.set('detail', p.currency + ':' + p.symbol)
      if (edit) next.set('edit', 'plan')
    }
    setParams(next, { replace: true })
  }
  const open = (owner: AssetOwner, p: AssetPosition) => select(owner, p)
  const attentionPanel = <Attention key={scope} open={open} importedAt={snapshot.imported_at} summaries={snapshot.summaries}
    {...{ scope, query, insights }} />
  const desc = direction === 'desc'
  const onSort = (field: Sort) => {
    setDirection(field === sort && desc ? 'asc' : 'desc')
    setSort(field)
  }
  const rows = summary?.positions.filter(p => {
    const check = query.checks[holdingKey(summary.owner, p)]
    return (market === 'all' || p.currency === market) &&
      (attention === 'all' || needsAttention(check))
  }).sort((a, b) => desc ? b[sort] - a[sort] : a[sort] - b[sort]) ?? []
  const showReasons = summary?.positions.some(p => insights[holdingKey(summary.owner, p)]?.reason)
  const current = detail ? rows.indexOf(detail) : -1
  const scopeTools = <div className="pa-tools">
    {!summary && <label>
      <input type="checkbox" checked={shared === 'common'} onChange={e => setShared(e.target.checked ? 'common' : 'all')} />
      只看共同持股
    </label>}
    <div role="group" aria-label="市場篩選">
      {(Object.keys(markets) as Market[]).map(m => <button key={m} type="button" aria-pressed={m === market}
        onClick={() => setMarket(m)}>{markets[m]}</button>)}
    </div>
    {summary && <button type="button" className="pa-review" aria-pressed={attention === 'review'}
      onClick={() => setAttention(attention === 'review' ? 'all' : 'review')}>
      <ListFilter size={15} aria-hidden="true" />{attention === 'review' ? '取消篩選' : '需留意'}
    </button>}
  </div>
  return <>
    {summary ? <>
      <div className={fold === 'closed' ? 'pa-hero pa-folded' : 'pa-hero'}>
        <Balance summary={summary} folded={fold === 'closed'} toggle={() => setFold(fold === 'closed' ? 'open' : 'closed')} />
        <AllocationMap summary={summary} active={active} selected={detail?.symbol} highlight={setActive} amount={money} percent={percent}
          name={p => insights[holdingKey(summary.owner, p)]?.name}
          select={p => p ? open(summary.owner, p) : cashDialog.current?.showModal()} />
      </div>
      <dialog className="pa-cash-dialog" aria-labelledby="pa-cash-title" ref={cashDialog}>
        <div className="pa-line">
          <h2 id="pa-cash-title">{summary.owner} · 現金明細</h2>
          <button type="button" aria-label="關閉" onClick={() => cashDialog.current?.close()}><X size={18} /></button>
        </div>
        <div className="pa-line"><strong>現金合計 · TWD</strong><strong>{money(summary.cash_twd)} · {percent(summary.cash_ratio)}</strong></div>
        <div className="pa-line"><span>台幣現金</span><b>NT$ {money(summary.cash.TWD)}</b></div>
        <div className="pa-line"><span>美元現金</span><b>US$ {money(summary.cash.USD)}</b></div>
        <p className="pa-note">匯率 {Number(snapshot.usd_twd.toFixed(6))}，美元折合台幣 {money(summary.cash.USD * snapshot.usd_twd)} 元。</p>
      </dialog>
      {attentionPanel}
      <section className="pa-holdings">
        <div className="pa-line pa-tablehead">
          <h2>持股明細 <span>{rows.length} 檔</span></h2>{scopeTools}
        </div>
        {!rows.length ? <p className="pa-empty" role="status">{summary.positions.length
          ? '沒有符合這組篩選條件的持股。' : '目前無持股。'}</p> :
          <div className="pa-scroll"><table aria-label="持股明細">
            <thead><tr>
              <th scope="col">標的</th><th scope="col" className="pa-desktop">代碼</th>
              <SortHeading field="shares" label="股數" {...{ sort, desc, onSort }} />
              <th scope="col" className="pa-desktop pa-r">原幣股價</th>
              <SortHeading field="value_twd" label="市值 · TWD" {...{ sort, desc, onSort }} />
              <th scope="col" className="pa-desktop pa-r">占總資產</th>
              {showReasons && <th scope="col" className="pa-desktop">買入理由</th>}
              <th scope="col" className="pa-status">近況</th>
              <th scope="col" className="pa-desktop pa-chevron" aria-label="詳情" />
            </tr></thead>
            <tbody>{rows.map(p => {
              const key = holdingKey(summary.owner, p)
              const insight = insights[key]
              const weight = percent(summary.total_twd > 0 ? p.weight : null)
              return <tr key={key} className={p.symbol === (active ?? detail?.symbol) ? 'pa-lit' : ''}
                onMouseEnter={() => setActive(p.symbol)} onMouseLeave={() => setActive(null)}
                onClick={() => open(summary.owner, p)}>
                <td><button type="button" aria-label={p.symbol + ' 持股明細'}
                  onFocus={() => setActive(p.symbol)} onBlur={() => setActive(null)}>
                  <PositionName position={p} name={insight?.name} />
                </button></td>
                <td className="pa-desktop pa-code">{p.symbol}</td>
                <td className="pa-desktop pa-r">{quantity.format(p.shares)}</td>
                <td className="pa-desktop pa-r"><small>{p.currency}</small>{price.format(p.price)}</td>
                <td className="pa-r pa-amount">{money(p.value_twd)}<small className="pa-mobile">{weight}</small></td>
                <td className="pa-desktop pa-r">{weight}</td>
                {showReasons && <td className="pa-desktop pa-reason">{insight?.reason || '—'}</td>}
                <td className="pa-status"><Status insight={query.checks[key]} /></td>
                <td className="pa-desktop pa-chevron"><ChevronRight size={15} aria-hidden="true" /></td>
              </tr>
            })}</tbody>
          </table></div>}
      </section>
    </> : <>
      <div className="pa-line pa-compare-tools"><p className="pa-note">並排比較，金額與占比分開計算。</p>{scopeTools}</div>
      <div className="pa-comparison">
        {owners.map(owner => <Balance key={owner} summary={snapshot.summaries[owner]} paired />)}
      </div>
      {attentionPanel}
      <section className="pa-holdings pa-scroll">
        <ComparedPositions snapshot={snapshot} market={market} shared={shared === 'common'} insights={insights} checks={query.checks} open={open} />
      </section>
    </>}
    <p className="pa-note pa-footnote">美元換算匯率 {Number(snapshot.usd_twd.toFixed(6))} · 占比以各帳戶含現金總資產計算，尚無歷史占比可比較。試算表未提供成交成本。</p>
    {owner && detail && <HoldingDetails scope={scope} owner={owner} position={detail} importedAt={snapshot.imported_at}
      onClose={() => select()} editing={params.get('edit') === 'plan'} onEdit={editing => select(owner, detail, editing)}
      previous={current > 0 ? () => open(owner, rows[current - 1]) : undefined}
      next={current >= 0 && current + 1 < rows.length ? () => open(owner, rows[current + 1]) : undefined} />}
  </>
}

export function PersonalAssets() {
  const { user } = useSession()
  const [scope, setScope] = useAssetScope()
  const [showSource, setShowSource] = useState(false)
  const query = useAccountAssets()
  const denied = isApiError(query.error) && [401, 403].includes(query.error.status)
  const snapshot = user && !denied ? query.data?.snapshot : null
  const sync = user && !denied ? query.data?.sync : null
  return <div className="personal-assets">
    <header className="pa-line pa-header">
      <div className="pa-account">
        <h1>資產總覽</h1>
        <div className="pa-scope" role="group" aria-label="資產範圍">
          {scopes.map(key => <button type="button" key={key} aria-pressed={scope === key} onClick={() => setScope(key)}>
            {key === 'both' ? '一起' : key}
          </button>)}
        </div>
        <Link className="pa-brief" to="/research?view=market">市場盤後 →</Link>
      </div>
      {snapshot && <button type="button" className="pa-asof" aria-expanded={showSource}
        onClick={() => setShowSource(!showSource)}>
        原表 {timestamp(snapshot.sheet_modified_at)} · 最後匯入 {timestamp(snapshot.imported_at)} <Info size={15} aria-label="資料來源" />
      </button>}
    </header>
    {(!snapshot || showSource) && <section className="pa-source">
      <div className="pa-line">
        <strong>{snapshot?.source === 'xlsx' ? '手動匯入 Excel' : 'Google 試算表 · 本機 Codex 快照'}</strong>
        <button type="button" onClick={() => void query.refetch()} disabled={!user || query.isFetching}>
          <RefreshCw size={15} aria-hidden="true" />重新讀取本機快照
        </button>
      </div>
      {snapshot && <p>匯入時間 {timestamp(snapshot.imported_at)} · 原表修改 {timestamp(snapshot.sheet_modified_at)}（台北時間）</p>}
      {sync && <p>上次同步嘗試 {timestamp(sync.checked_at)} · {sync.status === 'ok' ? '成功' : sync.status === 'error' ? '失敗' : '狀態待核對'}</p>}
      <p>台灣時間每日 22:00 由本機 Codex 同步。原試算表唯讀，與模擬帳戶分開，不會送出委託。</p>
    </section>}
    {query.isPending && <p role="status">正在讀取本機快照…</p>}
    {sync && (sync.failed || sync.status === 'unknown') && <p className="pa-warning" role="alert">
      {sync.failed ? <>試算表同步失敗 · {timestamp(sync.checked_at)}</> : '上次同步狀態無法確認'}。
      {snapshot ? '目前顯示上次成功匯入的持股，暫停個人退出判讀。' : '目前沒有可用的持股快照。'}
    </p>}
    {query.isError && <p role="alert" className="pa-warning">
      無法讀取本機快照。{query.error.message}{snapshot && '下方保留上一次成功讀取的資料。'}
    </p>}
    {query.isSuccess && !snapshot && <div role="status" className="pa-empty">
      <strong>尚未匯入本機快照</strong>
      <p>匯入資產資料後，即可查看現金、台美股配置與共同持股。</p>
    </div>}
    {snapshot && query.data?.stale && <p className="pa-warning" role="status">
      快照已過期。以下為匯入時的價格與餘額，重新讀取只會檢查本機是否已有新快照。
    </p>}
    {snapshot && <AssetOverview key={user?.id} snapshot={snapshot} scope={scope} />}
    {!denied && <AssetImport />}
  </div>
}
