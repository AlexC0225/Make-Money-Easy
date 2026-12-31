import { volumeText } from '../market/marketPulse'
import { useReadEvidence } from '../../workspace/readEvidence'
import { tapeLink } from '../intraday/session'
import { Link } from 'react-router-dom'
import type { AssetScope } from '../portfolio/assetScope'
import { ideaParams, label, money, states, type Idea } from './ideaFeed'
import { BreakoutStudy } from './BreakoutStudy'

export function IdeaChart({ idea }: { idea: Idea }) {
  const { closes, facts } = idea
  if (!facts || closes.length < 2) return null
  const low = Math.min(...closes, facts.high)
  const high = Math.max(...closes, facts.high)
  const y = (value: number) => 101 - 90 * (value - low) / (high - low || 1)
  const line = closes.map((v, n) => [n * 560 / (closes.length - 1), y(v)].join(',')).join(' ')
  return <figure className="idea-chart">
    <svg viewBox="0 0 560 112" preserveAspectRatio="none" role="img"
      aria-label={'近 21 日收盤走勢，最後收盤 ' + money(facts.price) + '，前 20 日高點 ' + money(facts.high)}>
      <line x1="0" x2="560" y1={y(facts.high)} y2={y(facts.high)} stroke="var(--subtle)" strokeDasharray="5 5" />
      <polyline points={line} stroke="var(--accent)" strokeWidth="2.25" fill="none" vectorEffect="non-scaling-stroke" />
    </svg>
    <figcaption><small>近 21 日收盤</small><small>虛線為前 20 日高點 {money(facts.high)}</small></figcaption>
  </figure>
}

function Source({ url, children }: { url: string; children: string }) {
  return /^https:\/\//.test(url) ? <a href={url} target="_blank" rel="noopener noreferrer">{children} ↗</a> : <span>{children}</span>
}

export function IdeaEvidence({ idea, archived = false }: { idea: Idea; archived?: boolean }) {
  const { facts, market } = idea
  const { element, reviewed } = useReadEvidence(!archived && idea.state === 'new' ? idea.revision : undefined)
  return <>
    <header ref={element} className="idea-row">
      <h2>{idea.name} <small>{idea.code} · {label[market]}</small></h2>
      <span>{archived ? '決策當時' : reviewed ? '已查看 · 依據未變' : states[idea.state]}</span>
    </header>
    <div className="idea-story">
      <h3>{idea.reasons.join(' ＋ ')}</h3>
      {facts && <>
        <p>{facts.day} 收盤 <b>{money(facts.price)} {idea.currency}</b>，{facts.breakout ? '突破' : '未突破'}前 20 日高點 {money(facts.high)}。
          成交 {money(facts.volume)} 股，前 20 日均量 {money(facts.average_volume)} 股，<b>{volumeText(facts.ratio)}</b>。</p>
        <Source url={idea.source}>{market === 'US' ? 'Yahoo Finance 日線' : market === 'OTC' ? '櫃買中心日報' : '證交所日報'}</Source>
      </>}
      {idea.events.map(e => <div className="idea-event" key={e.day + e.text}>
        <p>{e.text}</p><small>{e.day} <Source url={e.source}>{e.kind}</Source></small>
      </div>)}
      {!archived && <IdeaChart idea={idea} />}
    </div>
    <section className="idea-section">
      <h3>反方證據與失效條件</h3>
      <p>{idea.counter.join(' ')}</p><p>{idea.invalidation}</p>
      <p><b>下一步</b> {idea.next_check}</p>
    </section>
    {archived && idea.scenario && <p>當時假設開盤高於 {money(idea.scenario.floor)} 且不超過 {money(idea.scenario.ceiling)} {idea.currency}。{idea.scenario.exit}</p>}
  </>
}

export function TestIdea({ idea, owner }: { idea: Idea; owner: AssetScope }) {
  if (idea.market !== 'US' && idea.scenario) return <>
    <BreakoutStudy stock={idea} owner={owner} key={owner + idea.revision} />
    <Link to={'/research?' + ideaParams(idea, owner, true)}>帶入策略驗證（僅唐奇安）→</Link>
  </>
  return <Link className="close-cta" to={'/research?' + ideaParams(idea, owner, true)}>帶入策略驗證 →</Link>
}

export function StudyLinks({ idea }: { idea: Idea }) {
  const symbol = encodeURIComponent(idea.code)
  return <div className="close-actions">
    <Link to={tapeLink(idea.code, idea.market)}>分時走勢 →</Link>
    {idea.market === 'US' ? <Link to={'/research?view=us&symbol=' + symbol}>美股研究 →</Link> : <>
      <Link to={'/research?view=chart&symbol=' + symbol}>個股判讀 →</Link>
      {idea.market === 'TSEC' && <Link to={'/research?view=revenue&symbol=' + symbol}>基本面 →</Link>}
    </>}
  </div>
}
