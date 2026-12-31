import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { request } from '../../api/client'
import { volumeText } from '../market/marketPulse'
import { ScopePicker } from '../../workspace/ScopePicker'
import { useDeskScope } from '../../workspace/scope'
import { IdeaEvidence, StudyLinks, TestIdea } from './IdeaEvidence'
import { ScenarioEstimate } from './ScenarioEstimate'
import { errorText, ideaParams, label, money, scopeName, states, useDailyIdeas, useDecisions,
  type Decision, type Idea, type Screen } from './ideaFeed'
import './DailyIdeas.css'

const groups = ['ongoing', 'observe', 'lapsed'] as const

function DecisionActions({ idea, previous }: { idea: Idea; previous?: Decision }) {
  const { scope } = useDeskScope()
  const cache = useQueryClient()
  const [note, setNote] = useState('')
  const change = useMutation({
    mutationFn: (action: Decision['action']) => request<Decision>('/desk/decisions', {
      method: 'POST', cache: 'no-store',
      body: JSON.stringify({ action, owner: scope, revision: idea.revision, note: note.trim() || null }),
    }),
    onSuccess: () => {
      void cache.invalidateQueries({ queryKey: ['desk-decisions'] })
      void cache.invalidateQueries({ queryKey: ['watchlist'] })
    },
    retry: false,
  })
  const last = change.data ?? previous
  return <section className="idea-section">
    <details><summary>補充決定理由（選填）</summary>
      <textarea aria-label="決定理由" rows={2} maxLength={400} value={note} onChange={e => setNote(e.target.value)} /></details>
    <div className="close-actions">
      <button disabled={change.isPending} onClick={() => change.mutate('track')}>追蹤</button>
      <button disabled={change.isPending} onClick={() => change.mutate('skip')}>略過</button>
      <TestIdea idea={idea} owner={scope} />
    </div>
    {change.error && <p role="alert">{errorText(change.error)}</p>}
    {last && <p role="status">{scopeName(scope)} 已{last.action === 'track' ? '記下追蹤' : '略過這次線索'}，保留當時依據。 <Link to={'/research?view=watchlist&owner=' + scope + '#decisions'}>查看決策</Link></p>}
    <small>追蹤會加入共用關注，略過只記錄這次決定。{idea.market !== 'US' && idea.scenario
      ? '同條件回測會檢查量比與隔日開盤區間，採預設 10% 預算。'
      : '帶入策略驗證只測技術規則，未驗證事件、量比或開盤區間。'}</small>
  </section>
}

function Coverage({ data }: { data: Screen }) {
  const { tw, us } = data
  return <>
    <div className="idea-coverage">
      {([['台股', tw], ['美股', us]] as const).map(([market, stats]) =>
        <span key={market}><b>{market}</b><span>{stats.as_of ?? '待核對'}</span>
          <span>已查 {stats.checked.toLocaleString()} / {stats.total.toLocaleString()} 檔</span></span>)}
      <details><summary>範圍與排序</summary>
        <p>已查檔數按最近 21 個交易日完整價量計算。台股取上市、上櫃股票與台幣 ETF。美股取關注與 {us.movers} 檔異動股，並非全市場。</p>
        <p>收盤突破前 20 日最高價且成交量達前 20 日均量 1.5 倍才優先。上市公司營收年增及月增均為正，或有特定公司事件，也能獨立入選。</p>
        <p>先看兩種理由並存，再按量比（最多計 5 倍）乘以收盤相對前高的比例排序。有新事件時保留至少一席。同一股票合併理由，排除本範圍的持股與台股排除清單。優先研究最多三檔。</p>
        <p>上市公司月營收來源日 {tw.revenue ?? '待核對'}，重大訊息 {tw.disclosures ?? '待核對'}。美股只核對已收錄的新聞標題，{us.event_gaps} 檔事件資料有缺口。事件最多回看七天。</p>
        <Link to="/research?view=coverage">完整台股資料範圍 →</Link>
      </details>
    </div>
    {(tw.issue || us.issue || !data.holdings_known || !tw.disclosures || !tw.revenue) &&
      <p className="close-warn">{tw.issue} {us.issue} {!data.holdings_known && '尚無有效資產快照，無法排除既有部位。'}
        {(!tw.disclosures || !tw.revenue) && '上市公司事件或月營收來源有缺口。'}</p>}
  </>
}

function IdeaList({ data }: { data: Screen }) {
  const [params, setParams] = useSearchParams()
  const { scope } = useDeskScope()
  const history = useDecisions(scope)
  const options = [...data.picks, ...groups.flatMap(g => data[g])]
  const explicit = params.has('market') && params.has('symbol')
  const selected = explicit ? options.find(i => i.code === params.get('symbol') && i.market === params.get('market'))
    : data.picks[0]
  const records = history.data?.rows ?? []
  const current = selected && ideaParams(selected, scope).toString()
  const requested = params.toString()
  useEffect(() => {
    if (current && current !== requested) setParams(current, { replace: true })
  }, [current, requested, setParams])
  const article = useRef<HTMLElement>(null)
  const pendingFocus = useRef<string | null>(null)
  function focusDetail() {
    article.current?.focus({ preventScroll: true })
    article.current?.scrollIntoView({ block: 'start' })
  }
  useLayoutEffect(() => {
    if (pendingFocus.current !== selected?.revision) return
    pendingFocus.current = null
    focusDetail()
  }, [selected?.revision])
  function row(idea: Idea) {
    const last = records.find(record => record.evidence.revision === idea.revision)
    const facts = idea.facts
    const summary = idea.scenario && facts ? '收盤 ' + money(facts.price) + ' · ' + volumeText(facts.ratio)
      : idea.events[0]?.text ?? (facts && '收盤 ' + money(facts.price) + ' · ' + volumeText(facts.ratio))
    return <button type="button" className="idea-choice" key={idea.id} aria-pressed={idea === selected}
      onClick={() => {
        if (window.matchMedia('(max-width: 800px)').matches) {
          if (idea === selected) focusDetail()
          else pendingFocus.current = idea.revision
        }
        setParams(ideaParams(idea, scope), { replace: true })
      }}>
      <span className="idea-row"><b>{idea.name}</b><small>{label[idea.market]} · {idea.code}</small></span>
      <span>{idea.reasons.join(' ＋ ')} {last && (last.action === 'track' ? ' · 已追蹤' : ' · 已略過')}</span>
      <small>{summary}</small>
    </button>
  }
  return <div className="idea-split">
    <aside tabIndex={-1} aria-label="研究清單">
      <h2>優先研究 {data.picks.length} 檔</h2>
      {history.isError && <p role="alert">無法核對已做的決定。 <button type="button" onClick={() => void history.refetch()}>重試</button></p>}
      {data.picks.map(row)}
      {!data.picks.length && <p>已核對範圍內沒有新增的優先線索。</p>}
      {groups.map(group => data.counts[group] > 0 && <details key={group} className="idea-rest" open={selected?.state === group || undefined}>
        <summary>{states[group]} {data.counts[group]} 檔</summary>
        {data.counts[group] > data[group].length && <small>列出前 {data[group].length} 檔</small>}
        <div className="idea-options">{data[group].map(row)}</div>
      </details>)}
    </aside>
    {selected ? <article ref={article} tabIndex={-1} key={selected.revision} aria-label="研究依據">
      <button type="button" className="idea-return" onClick={e => {
        const list = e.currentTarget.closest('.idea-split')?.querySelector('aside')
        list?.querySelector<HTMLButtonElement>('[aria-pressed=true]')?.focus()
        list?.scrollIntoView({ block: 'start' })
      }}>↑ 返回清單</button>
      <IdeaEvidence idea={selected} />
      <StudyLinks idea={selected} />
      <ScenarioEstimate idea={selected} />
      <DecisionActions idea={selected} previous={records.find(r => r.evidence.revision === selected.revision)} />
    </article> : explicit ? <article role="status"><h2>原本選取的標的已離開清單</h2>
      <p>資料、篩選或帳戶已改變。請重新選擇標的，或到關注與決策核對當時依據。</p>
      <Link to="/research?view=watchlist#decisions">查看歷史決策 →</Link>
    </article> : <article><h2>可以先結束今天的研究</h2>
      <p>不必湊足三檔。若想了解行情，可查看市場盤後或展開其他線索。</p>
      <Link to="/research?view=market">市場盤後 →</Link>
    </article>}
  </div>
}

export function DailyIdeas() {
  const { scope } = useDeskScope()
  const feed = useDailyIdeas(scope)
  return <section className="daily-ideas">
    <div className="close-line">
      <div className="idea-controls"><h1>今日機會</h1><ScopePicker /></div>
      <div className="idea-controls">
        <Link to="/research?view=candidates&list=ranked">全部台股策略命中</Link>
        <button disabled={feed.isFetching} onClick={() => void feed.refetch()}>重新核對</button>
      </div>
    </div>
    {feed.isPending ? <p role="status">核對近期量價與公司事件…</p> : feed.isError ?
      <p role="alert">機會清單暫時無法讀取。可先檢查 <Link to="/investments">個人持股</Link>。{errorText(feed.error)}</p>
      : <><Coverage data={feed.data} /><IdeaList data={feed.data} /></>}
  </section>
}
