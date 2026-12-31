import { ArrowUpRight, LockKeyhole, Minus, Plus, RefreshCw } from 'lucide-react'
import { Link } from 'react-router-dom'
import { holdingKey, rules, useHoldingInsights, type HoldingReading } from './holdingInsights'
import { observations, statusText, useHoldingChecks, type HoldingCheck } from './holdingChecks'
import { responses } from './holdingPlan'
import { useHoldingResearch, type ResearchDocument, type Finding, type usePublicResearch } from './holdingResearch'
import { useAssetScope } from '../portfolio/assetScope'
import type { AssetOwner, AssetPosition } from '../portfolio/assetTypes'
import './ResearchReport.css'

type Props = {
  owner: AssetOwner
  position: AssetPosition
  importedAt: string
  mode: 'drawer' | 'page'
  onEdit?: () => void
}
type Research = ReturnType<typeof usePublicResearch>
const sources = {
  revenue: { label: '月營收', date: '出表', heading: '報表摘錄', link: '證交所資料' },
  income: { label: '一般業損益表', date: '出表', heading: '報表摘錄', link: '證交所資料' },
  disclosure: { label: '重大訊息', date: '出表', heading: '公告內容', link: '證交所資料' },
  filing: { label: 'SEC 申報', date: '申報', heading: '報表摘錄', link: 'SEC 申報文件' },
  quarterly: { label: '季度財務', date: '財季', heading: '財務摘要', link: 'Yahoo Finance' },
  etf: { label: 'ETF 行情', date: '收盤', heading: '行情摘要', link: 'Yahoo Finance' },
  market: { label: '美股行情', date: '收盤', heading: '行情摘要', link: 'Yahoo Finance' },
}
const price = new Intl.NumberFormat('zh-TW', { minimumFractionDigits: 2, maximumFractionDigits: 8 })

function Source({ doc, expanded, findings }: { doc: ResearchDocument; expanded: boolean; findings: Finding[] }) {
  const source = sources[doc.kind]
  const date = doc.announced_at ? doc.announced_at.slice(0, 10) + ' 發言' : doc.published + ' ' + source.date
  const firstLine = doc.text.split('\n')[0]
  const short = doc.kind === 'income' ? firstLine.split('此報表比率為').at(-1)?.split('，')[0] || firstLine :
    doc.kind === 'filing' || doc.kind === 'disclosure' ? firstLine.split('。').slice(0, 2).join('。') :
    firstLine.split('。')[0] + '。'
  return <details className="rr-doc" open={expanded}>
    <summary>
      <span className="rr-meta"><b>{doc.id}</b>{source.label}&ensp;{date}</span>
      <span className="rr-summary">
        {short.length > 100 ? short.slice(0, 100).replace(/[\d.,]+$/, '') + '…' : short}
        <Plus className="rr-plus" size={15} /><Minus className="rr-minus" size={15} />
      </span>
    </summary>
    <div className="rr-source">
      <div className="rr-between">
        <strong>{source.heading}</strong>
        <a href={doc.source} target="_blank" rel="noreferrer">{source.link} <ArrowUpRight size={13} /></a>
      </div>
      <blockquote>{doc.text}{doc.truncated ? '…（節錄）' : ''}</blockquote>
      {findings.map((item, idx) => <p key={idx}>已核對引文&ensp;「{item.quote}」</p>)}
      {doc.kind === 'disclosure' && <small>出表日期 {doc.published}</small>}
    </div>
  </details>
}

export function PublicResearch({ research, wide, us }: { research: Research; wide: boolean; us: boolean }) {
  const { data, error, refresh, loading, generate, busy, connected, checking, allowed } = research
  const analysis = data?.analysis
  const findings = analysis?.findings ?? []
  const ready = findings.length > 0
  const docs = data?.documents ?? []
  const submit = !ready && docs.length > 0 && analysis?.status !== 'cache_error'
  return <section className="rr-public" aria-label="公開資料">
    <div className="rr-between">
      <strong className="rr-accent">{ready ? 'AI 整理 · 公開資料' : '公開資料'}</strong>
      {data && <small>{ready ? '已核對 ' + findings.length + ' 則引文' : docs.length + ' 份資料'}</small>}
    </div>
    {!data && !loading && !error && us && <>
      <h2>美股公開資料</h2>
      <p>查詢這檔標的的財務或行情資料。只傳送代碼，不會呼叫模型。</p>
      <button type="button" className="rr-button" onClick={refresh}>查詢公開資料</button>
    </>}
    {loading && !data && <p aria-live="polite">正在核對{us ? '美股公開資料' : '營收、損益表與公告'}…</p>}
    {error && <p role="alert">{error.message} 請重新讀取資料。</p>}
    {data && <>
      {ready ? <>
        <div className="rr-findings">
          {findings.map((item, i) => <article key={i}>
            {i === 0 ? <h2>{item.observation}</h2> : <strong>{item.observation}</strong>}
            <div className="rr-meta"><b>{item.ref}</b>{item.topic} · {item.nature}</div>
            <p>待查核&ensp;{item.follow_up}</p>
          </article>)}
        </div>
        <small>{analysis?.status === 'cached' ? '已儲存的研究' : '本次整理'} · {analysis?.model}
          {analysis?.generated_at && ' · ' + new Date(analysis.generated_at).toLocaleString('zh-TW', { timeZone: 'Asia/Taipei', hour12: false })}</small>
        <h3>查看依據</h3>
      </> : docs.length ? <>
        {wide && !us && <h2>查核公司資料</h2>}
        <p className="rr-lead">可直接查看資料，或請 ChatGPT 整理變化與待查事項。</p>
      </> : <h2>{us ? '暫時無法取得公開資料' : '尚無可供整理的資料'}</h2>}
      {docs.map((doc, i) => <Source key={data.revision + doc.id} doc={doc} expanded={(wide || us) && i === 0}
        findings={findings.filter(item => item.ref === doc.id)} />)}
      {data.limitations.length > 0 && <div className="rr-limits">
        {data.limitations.map(line => <small key={line}>{line}</small>)}
      </div>}
      {analysis?.message && analysis.status !== 'no_evidence' && <p className="rr-warning">{analysis.message}</p>}
      {(submit || ready) && <div className="rr-privacy">
        <LockKeyhole size={13} /><small>{ready ? '引文已比對，模型解讀仍需自行核對。' :
          `手動整理會使用方案額度，只傳送${us ? '標的' : '公司'}代碼及公開資料。`}帳戶、股數與計畫留在本機。</small>
      </div>}
      {submit && !checking && !connected && <p>尚未連上 ChatGPT。請在本機完成授權後重新讀取。</p>}
    </>}
    {(data || error) && <div className="rr-actions">
      {submit && (connected || busy) && <button type="button" className="rr-button" onClick={generate} disabled={!allowed}>
        {busy ? '正在整理…' : '用 ChatGPT 整理'}
      </button>}
      <button type="button" className="rr-text" disabled={busy || loading} onClick={refresh}>
        <RefreshCw size={13} />{loading ? '讀取中…' : '重新讀取資料'}
      </button>
      {submit && <a className="rr-usage" href="https://chatgpt.com/settings/usage" target="_blank" rel="noreferrer">方案用量 <ArrowUpRight size={12} /></a>}
    </div>}
  </section>
}

function Technical({ reading, check }: { reading?: HoldingReading; check?: HoldingCheck }) {
  if (!check) return <section className="rr-technical"><h3>技術觀察</h3><p>尚無最新行情，暫停判讀。</p></section>
  const bars = check.as_of && reading?.as_of === check.as_of && reading.close === check.close ? reading.prices ?? [] : []
  const low = Math.min(...bars, check.support20 ?? Infinity)
  const span = Math.max(...bars, check.support20 ?? -Infinity) - low || 1
  const y = (n: number) => 88 - (n - low) / span * 78
  return <section className="rr-technical">
    <div className="rr-between"><h3>技術觀察</h3>{check.as_of && <small>{check.as_of} 收盤 · {check.currency}</small>}</div>
    <div className="rr-between">
      {check.close != null && <strong className="rr-price">{price.format(check.close)}</strong>}
      <strong className={check.level !== 'normal' ? 'rr-warning' : ''}>{statusText(check)}</strong>
    </div>
    {bars.length > 1 && <figure>
      <svg viewBox="0 0 440 98" preserveAspectRatio="none" role="img" aria-label={`近 ${bars.length} 日收盤與支撐線`}>
        {[12, 49, 86].map(h => <line key={h} y1={h} y2={h} x2="440" stroke="var(--line)" />)}
        {check.support20 != null && <line x2="440" y1={y(check.support20)} y2={y(check.support20)} stroke="var(--alert)" strokeDasharray="5 5" />}
        <polyline points={bars.map((value, i) => [i * 440 / (bars.length - 1), y(value)].join(',')).join(' ')}
          stroke="var(--accent)" fill="none" strokeWidth="2" vectorEffect="non-scaling-stroke" />
      </svg>
      <figcaption className="rr-between"><span>近 {bars.length} 日收盤</span>
        {check.support20 != null && <span>前 20 日低點 {price.format(check.support20)}</span>}</figcaption>
    </figure>}
    {check.support10 != null && <p>本次參考值 · 前 10 日低點 {price.format(check.support10)}
      {bars.length <= 1 && check.support20 != null && <> · 前 20 日低點 {price.format(check.support20)}</>}</p>}
    {check.impact_estimate != null && <p>按快照股數估算單日影響 {check.currency} {price.format(check.impact_estimate)}，未計入買賣與匯差。</p>}
    {check.source.startsWith('https://') ? <a className="rr-text" href={check.source} target="_blank" rel="noreferrer">查看收盤來源 ↗</a> : <small>{check.source}</small>}
    <div className="rr-observations">
      {observations(check).map(item => <div key={item.id}>
        <small>{item.as_of?.slice(0, 10)} {item.state === 'ongoing' && ' · 持續留意'}</small>
        {item.kind !== 'gap' && item.kind !== 'price' && <p><strong>{item.title}</strong></p>}
        {item.kind !== 'event' && <p className={item.kind === 'gap' ? 'rr-warning' : ''}>{item.detail}</p>}
        {(item.kind === 'exit' || item.kind === 'event') && <small>{item.next_check}</small>}
        {item.kind === 'event' && item.source.startsWith('https://') &&
          <a className="rr-text" href={item.source} target="_blank" rel="noreferrer">查看原文 ↗</a>}
      </div>)}
    </div>
    <small>{check.event_scope}</small>
  </section>
}

function CompanyReview({ owner, position, mode, onEdit, importedAt, reading }: Props & { reading?: HoldingReading }) {
  const wide = mode === 'page'
  const research = useHoldingResearch(owner, position, importedAt, reading?.version)
  const check = useHoldingChecks(importedAt).checks[holdingKey(owner, position)]
  const review = research.data?.review
  const plan = reading?.plan ?? review?.plan
  const technical = review?.technical ?? reading
  const us = position.currency === 'USD'
  const [scope] = useAssetScope()
  const etf = check && 'instrument_type' in check && check.instrument_type === 'ETF'
  const study = (view: 'us' | 'chart' | 'revenue' | 'disclosures') =>
    '/research?' + new URLSearchParams({ view, symbol: position.symbol, owner: scope })
  const edit = new URLSearchParams({ owner, detail: position.currency + ':' + position.symbol, edit: 'plan' })
  const rule = check ? check.exit_rule : plan?.exit_rule
  const hasNotes = !!(plan?.thesis || plan?.reasons.length || plan?.review || plan?.invalidation)
  const thesis = <section className="rr-plan" aria-label="個人持有計畫">
    <nav className="rr-actions" aria-label="持股研究捷徑">
      <Link to={study(us ? 'us' : 'chart')}>
        {us ? '美股研究' : '台股個股判讀'} <ArrowUpRight size={14} />
      </Link>
      {!us && !etf && <>
        <Link to={study('revenue')}>基本面</Link>
        <Link to={study('disclosures')}>重大訊息</Link>
      </>}
    </nav>
    <div className="rr-between">
      {hasNotes || rule ? <h3>{owner} 的持有計畫</h3> : <small>自動追蹤行情，持有計畫選填。</small>}
      {wide ? <Link to={'/investments?' + edit} className="rr-text">編輯計畫 <ArrowUpRight size={14} /></Link> :
        <button type="button" className="rr-text" onClick={onEdit}>編輯計畫</button>}
    </div>
    {!!plan?.reasons.length && <strong className="rr-accent">{plan.reasons.join('、')}</strong>}
    {plan?.thesis && <p className="rr-thesis">{plan.thesis}</p>}
    {!!review?.checks.length && <div className="rr-checks">
      {review.checks.map(check => <p key={check.term}><strong>{check.term}</strong>&ensp;{check.status} {check.references.join('、')}</p>)}
    </div>}
    {plan?.review && <p>下次檢查&ensp;{plan.review}</p>}
    {plan?.invalidation && <p>失效條件&ensp;{plan.invalidation}</p>}
    {rule && <p>退出條件&ensp;收盤低於{rules[rule]} · {check?.exit_status === 'triggered' ? '已觸發' :
      check?.exit_status === 'clear' ? '未觸發' : '資料不足，暫停判讀'}</p>}
    {rule && plan?.exit_rule === rule && plan.response &&
      <p>觸發時的原定計畫&ensp;<strong>{responses[plan.response]}</strong></p>}
  </section>
  const evidence = <PublicResearch research={research} wide={wide} us={us} />
  const context = <Technical reading={technical} check={check} />
  return wide ? <div className="rr rr-page">{evidence}<aside>{thesis}{context}</aside></div>
    : <div className="rr rr-drawer">{thesis}{context}{evidence}</div>
}

export function ResearchReport(props: Props) {
  const { insights, loading } = useHoldingInsights(props.importedAt)
  const reading = insights[holdingKey(props.owner, props.position)]
  if (loading && !reading) return <p>正在讀取持股…</p>
  return <CompanyReview {...props} reading={reading} />
}
