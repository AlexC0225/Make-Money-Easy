import { useRef, useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { ChevronRight } from 'lucide-react'
import { thresholds, type Candidate, type RouteKey, type Sample, type SelectionBatch } from '../lib/selection'
import type { AssetOwner } from '../types/personalAssets'
import './SelectionView.css'

type Props = {
  data: SelectionBatch
  owner: AssetOwner
  onOwner: (owner: AssetOwner) => void
  busy: 'refresh' | 'validate' | null
  onRefresh: () => void
  onValidate: () => void
  onWatch: (code: string) => void
  watching: string | null
  renderResearch: (code: string) => ReactNode
  classicUrl: string
}

type Route = RouteKey | 'all'
const routes = Object.keys(thresholds) as RouteKey[]
const pct = (value: number | null) => value == null ? '—' : (value * 100).toFixed(2) + '%'
const number = (value: number) => value.toLocaleString('zh-TW')
const rank = (item: Candidate, route: Route) => item.hits.find(hit => hit.route === route)?.rank

function ValidationRow({ label, sample }: { label: string; sample: Sample }) {
  const { mean, benchmark, excess, count, sufficient } = sample
  return <tr>
    <th scope="row">{label}<small>{sufficient ? '樣本達標' : '資料不足'}</small></th>
    <td>{number(count)}<small>{sample.days} 日</small></td>
    <td>{pct(mean)}</td>
    <td>{pct(benchmark)}</td>
    <td className={sufficient && excess ? (excess > 0 ? 'rise' : 'fall') : ''}>{pct(excess)}</td>
  </tr>
}

function Validation({ data }: { data: SelectionBatch }) {
  const [days, setDays] = useState<'5' | '20'>('20')
  const [stage, setStage] = useState<'out_of_sample' | 'in_sample'>('out_of_sample')
  const result = data.validation
  if (!result) return <p>尚無驗證結果。</p>
  const { costs, minimums } = result
  const period = result[stage]
  return <section className="sel-validation" aria-label="五條路線績效">
    <div className="sel-between">
      <h3>五條路線績效</h3>
      <div className="sel-cluster">
        <div className="sel-switch" role="group" aria-label="驗證區間">
          <button aria-pressed={stage === 'out_of_sample'} onClick={() => setStage('out_of_sample')}>樣本外</button>
          <button aria-pressed={stage === 'in_sample'} onClick={() => setStage('in_sample')}>樣本內</button>
        </div>
        <div className="sel-switch" role="group" aria-label="持有期間">
          {(['5', '20'] as const).map(d => <button key={d} aria-pressed={days === d}
            onClick={() => setDays(d)}>{d} 交易日</button>)}
        </div>
      </div>
    </div>
    {!data.validation_current && <p className="sel-caution">上次驗證截至 {result.as_of}，未採用於本批排序。</p>}
    <p>{period.start && period.end ? period.start + ' 至 ' + period.end : '尚無可驗證區間'} · {period.sessions} 交易日。
      每筆淨報酬已扣費稅與滑價，基準為同期符合流動性條件的股票平均淨報酬。</p>
    <table aria-label="各路線平均淨報酬與基準比較">
      <thead><tr><th scope="col">路線</th><th scope="col">筆數</th><th scope="col">淨報酬</th>
        <th scope="col">基準</th><th scope="col">超額</th></tr></thead>
      <tbody>{routes.map(key => <ValidationRow key={key} label={data.routes[key].label}
        sample={period.routes[key][days]} />)}</tbody>
    </table>
    <p>至少需 {minimums.count} 筆、{minimums.days} 個訊號日，個股與基準涵蓋率均達 {pct(minimums.coverage)}。
      訊號期間可能重疊，無法直接累計為帳戶報酬。</p>
    <details>
      <summary>查看資料涵蓋、成本與限制</summary>
      <p>依日期切分，前段為樣本內，後段為樣本外。每筆以 {number(costs.capital)} 元模擬次日開盤買入、第 {days} 個交易日收盤賣出。
        每次手續費率 {costs.fee_rate.toLocaleString('zh-TW', { style: 'percent', maximumFractionDigits: 6 })}（最低 {costs.minimum_fee} 元）、賣出稅率 {pct(costs.tax_rate)}，單邊滑價 {costs.slippage_bps} 個基點。</p>
      <p>使用現行上市名單、產業分類及回填日線，可能有存活者偏差。財報與公告僅採當時已收錄的版本。
        期末尚未到期或缺進出價格的訊號不計入報酬。</p>
      {routes.map(key => {
        const s = period.routes[key][days]
        return <p key={key}><strong>{data.routes[key].label}</strong> · 可評估 {s.evaluated_days} 日、不重疊區間 {s.non_overlapping_windows} 段、
          缺價 {s.missing} 筆、未到期 {s.pending} 筆。個股涵蓋 {pct(s.coverage)}、基準涵蓋 {pct(s.benchmark_coverage)}。
          正報酬占比 {pct(s.win_rate)}、中位數 {pct(s.median)}、最差 {pct(s.worst)}。</p>
      })}
    </details>
  </section>
}

function RouteRules({ data, route }: { data: SelectionBatch; route: RouteKey }) {
  const stats = data.routes[route]
  const excluded = Object.entries(stats.excluded).sort((a, b) => b[1] - a[1])
  return <div className="sel-rules">
    <p><strong>{stats.label}門檻</strong> · {thresholds[route]}</p>
    <p>可評估 {stats.evaluated} 檔，資料不足 {data.eligible - stats.evaluated} 檔，
      通過 {stats.qualified} 檔，取前 {stats.ranked} 檔。</p>
    {excluded.length > 0 && <details>
      <summary>查看排除原因</summary>
      {excluded.map(([reason, count]) => <p key={reason}>{reason} · {count} 檔</p>)}
    </details>}
  </div>
}

function CandidateDetail({ data, item, route, watching, onWatch, renderResearch }:
  Pick<Props, 'data' | 'watching' | 'onWatch' | 'renderResearch'> & { item: Candidate; route: Route }) {
  const inQueue = data.queue.includes(item.code)
  const highlights = data.focus.includes(item.code)
  const hits = [...item.hits].sort((a, b) => Number(b.route === route) - Number(a.route === route))
  return <>
    <div className="sel-between">
      <h2>{item.name} <span>{item.code}</span></h2>
      <small>{item.industry && item.industry + ' · '}{item.close == null ? '缺收盤價' : '收盤 ' + number(item.close) + ' 元'}</small>
    </div>
    <ul className="sel-reasons">{item.why.map(why => <li key={why}>{why}</li>)}</ul>
    <div className="sel-cluster">
      <Link className="sel-chart" to={'/research?view=chart&symbol=' + encodeURIComponent(item.code)}>查行情</Link>
      <button disabled={item.watching || watching !== null} onClick={() => onWatch(item.code)}>
        {item.watching ? '已關注' : watching === item.code ? '加入中…' : '加入關注'}
      </button>
    </div>
    {hits.length === 0 && <p>這檔股票因持股或關注異動列入，未進入本批任一路線前 20 名。</p>}
    {hits.map(hit => <section key={hit.route} className="sel-hit">
      <div className="sel-between">
        <h3>{data.routes[hit.route].label}</h3>
        <small>{hit.new && '新進 · '}第 {hit.rank} 名 · {hit.score.toFixed(2)} 分</small>
      </div>
      <ul>{hit.reasons.map(reason => <li key={reason}>{reason}</li>)}</ul>
      {data.validation_current && data.validation &&
        <HitResults sample={data.validation.out_of_sample.routes[hit.route]['20']} />}
      <p>門檻 · {thresholds[hit.route]}</p>
      <div className="sel-risk"><strong>仍待確認</strong>
        {hit.risks.map(risk => <p key={risk}>{risk}</p>)}</div>
    </section>)}
    {hits.length > 0 && <small>分數僅用於同一路線內的排序，無法推算交易勝率。</small>}
    <div className="sel-research">
      {highlights && <strong>建議優先核對公開資料</strong>}
      {data.stale ? <p>請先同步行情並更新選股，再整理單檔資料。</p>
        : inQueue ? renderResearch(item.code) : <p>僅開放優先名單內的股票使用單檔整理。</p>}
    </div>
  </>
}

function HitResults({ sample }: { sample: Sample }) {
  if (sample.count === 0) return <p>20 日樣本外尚無完整紀錄，待資料累積。</p>
  return <p>20 日樣本外平均淨報酬 {pct(sample.mean)}，同期基準 {pct(sample.benchmark)}。
    共 {number(sample.count)} 筆，涵蓋 {sample.days} 個訊號日。
    {!sample.sufficient && '樣本不足。'}
    {sample.mean != null && sample.mean < 0 && (sample.excess ?? 0) > 0 && '雖高於基準，平均仍有虧損。'}</p>
}

export function SelectionView({ data, owner, onOwner, busy, onRefresh, onValidate, onWatch, watching, renderResearch, classicUrl }: Props) {
  const [route, setRoute] = useState<Route>('all')
  const [code, setCode] = useState('')
  const [expanded, setExpanded] = useState(false)
  const [results, setResults] = useState(false)
  const detail = useRef<HTMLElement>(null)
  const list = useRef<HTMLDivElement>(null)
  const queue = data.queue.flatMap(symbol => data.candidates.find(item => item.code === symbol) ?? [])
  const others = data.candidates.filter(item => !data.queue.includes(item.code))
  const rows = route === 'all' ? expanded ? [...queue, ...others] : queue
    : data.candidates.filter(item => rank(item, route) != null).sort((a, b) => rank(a, route)! - rank(b, route)!)
  const selected = rows.find(item => item.code === code) ?? rows[0]

  function changeRoute(next: Route) {
    setRoute(next)
    setExpanded(false)
    setCode('')
    if (list.current) list.current.scrollTop = 0
  }

  function select(symbol: string) {
    setCode(symbol)
    if (window.matchMedia('(max-width: 835px)').matches) {
      requestAnimationFrame(() => {
        detail.current?.focus({ preventScroll: true })
        detail.current?.scrollIntoView({ block: 'start' })
      })
    }
  }

  return <section className="selection-view" aria-label="五路選股">
    <div className="sel-between sel-title">
      <div className="sel-cluster">
        <h1>精選股票</h1><small>上市普通股 · {data.as_of} 收盤{data.stale && ' · 上次結果'}</small>
        <div className="sel-switch" role="group" aria-label="持股帳戶">
          {(['CCC', 'YA'] as const).map(name => <button key={name} aria-pressed={owner === name}
            disabled={!!busy || watching !== null} onClick={() => onOwner(name)}>{name}</button>)}
        </div>
      </div>
      <div className="sel-cluster">
        <Link to={classicUrl}>原有技術策略</Link>
        <button disabled={!!busy} onClick={() => { setResults(true); onValidate() }}>
          {busy === 'validate' ? '驗證中…' : '驗證五條路線'}
        </button>
        <button className="primary-button" disabled={!!busy} onClick={onRefresh}>{busy === 'refresh' ? '更新中…' : '更新選股'}</button>
      </div>
    </div>
    <div className="sel-between sel-overview">
      <div className="sel-funnel">
        <span>全市場<strong>{number(data.universe)}</strong></span>
        <span>符合流動性<strong>{number(data.eligible)}</strong></span>
        <span>命中路線<strong>{number(data.shortlisted)}</strong></span>
        <span>優先研究<strong>{queue.length}</strong></span>
      </div>
      {data.validation && <button className="sel-text" aria-expanded={results} onClick={() => setResults(!results)}>
        {results ? '收合驗證結果' : '查看驗證結果'}
      </button>}
    </div>
    {data.notices.length > 0 && <div className="sel-notices">
      {data.notices.map(notice => <p key={notice}>{notice}</p>)}
    </div>}
    {results && busy !== 'validate' && <Validation data={data} />}
    <div className="sel-routes" role="group" aria-label="選股路線">
      <button aria-pressed={route === 'all'} onClick={() => changeRoute('all')}>全部 <span>{data.candidates.length}</span></button>
      {routes.map(key => <button key={key} aria-pressed={route === key} onClick={() => changeRoute(key)}>
        {data.routes[key].label} <span>{data.candidates.filter(item => rank(item, key) != null).length}</span>
      </button>)}
    </div>
    <div className="sel-between sel-heading">
      <h3>{route === 'all' ? expanded ? '全部候選' : '研究優先名單' : data.routes[route].label + '前 20 名'} <small>{rows.length} 檔</small></h3>
      <small>{route === 'all' ? '持股異動優先，再看關注異動與候選。優先名單最多 10 檔。' : '依路線評分排序，已隱藏的非持股不列出。'}</small>
    </div>
    {route === 'all' ? <details className="sel-method">
      <summary>查看篩選與優先排序方式</summary>
      <p>當日行情可用 {number(data.confirmed)} 檔。先確認 65 日行情完整、近 20 個交易日每日成交額達 1 億元，
        再合併五條路線各前 20 名。另納入持股及關注的技術警訊、資料更新或退出排名等異動。</p>
      <p>同類別先看技術警訊、資料更新，再參考 20 日樣本外表現、新進排名及命中路線。
        路線須樣本達標，至少有兩段不重疊區間，平均淨報酬為正且高於同期基準，才會提高順位。
        標記「優先核對」的股票有可查資料，最多 3 檔。僅在你選擇單檔整理時使用模型。</p>
    </details> : <RouteRules key={route} data={data} route={route} />}
    {!selected ? <p className="sel-empty">{route !== 'all' && !data.routes[route].evaluated
      ? '可用資料不足，暫時無法評估這條路線。' : '本批沒有可顯示的標的。'}</p>
      : <div className="sel-spread">
        <div>
          <div className="sel-list" ref={list}>
            <div className="sel-columns" aria-hidden="true"><span>#</span><span>標的</span><span>來源</span>
              <span>{route === 'all' ? '優先核對理由' : '入選理由'}</span></div>
            {rows.map((item, index) => {
              const hit = item.hits.find(h => h.route === route)
              const mainReason = hit?.reasons[0] ?? (item.priority === 'P2' && !item.warning && !item.update
                ? item.hits[0]?.reasons[0] : null) ?? item.why[0]
              return <button key={item.code} className="sel-row" aria-pressed={item === selected}
                onClick={() => select(item.code)}>
                <small>{String(hit?.rank ?? index + 1).padStart(2, '0')}</small>
                <span><strong>{item.name}</strong><small>{item.code}</small></span>
                <span className="sel-source">{item.held ? '持股' : item.watching ? '關注' : '候選'}
                  {item.held && item.watching && <small>關注</small>}</span>
                <span><span className="sel-brief">{mainReason}</span>
                  <small>{data.focus.includes(item.code) && <b>優先核對 · </b>}
                    {item.hits.map(h => data.routes[h.route].label).join('、') || '持股或關注異動'}</small>
                </span>
                <ChevronRight aria-hidden="true" size={16} />
              </button>
            })}
          </div>
          {route === 'all' && others.length > 0 && <button className="sel-text" aria-expanded={expanded}
            onClick={() => {
              setExpanded(!expanded)
              requestAnimationFrame(() => {
                const target = list.current?.querySelectorAll<HTMLButtonElement>('.sel-row')[expanded ? 0 : queue.length]
                target?.scrollIntoView({ block: 'nearest' })
                target?.focus({ preventScroll: true })
              })
            }}>{expanded ? '只看優先名單' : '顯示其餘 ' + others.length + ' 檔'}</button>}
        </div>
        <aside ref={detail} className="sel-detail" aria-label="標的詳情" tabIndex={-1}>
          <button className="sel-text sel-back" onClick={() => list.current?.querySelector<HTMLButtonElement>('[aria-pressed=true]')?.focus()}>返回清單</button>
          <CandidateDetail key={selected.code} data={data} item={selected} route={route} watching={watching}
            onWatch={onWatch} renderResearch={renderResearch} />
        </aside>
      </div>}
  </section>
}
