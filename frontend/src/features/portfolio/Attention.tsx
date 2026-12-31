import { useState } from 'react'
import { ChevronRight } from 'lucide-react'
import { useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { readEvidenceIds, useReadEvidence } from '../../workspace/readEvidence'
import { checkPriority, needsAttention, observations, type CheckItem, type HoldingCheck, type useHoldingChecks } from '../holdings/holdingChecks'
import { holdingKey, type HoldingReading } from '../holdings/holdingInsights'
import { shares, useShareHistory } from './shareHistoryData'
import type { AssetScope } from './assetScope'
import type { AssetOwner, AssetPosition, AssetSummary, Currency } from './assetTypes'
import './Attention.css'

type Entry = {
  owner: AssetOwner
  position: AssetPosition
  first?: CheckItem
  check?: HoldingCheck
  reading?: HoldingReading
}
type Props = {
  scope: AssetScope
  summaries: Record<AssetOwner, AssetSummary>
  importedAt: string
  query: ReturnType<typeof useHoldingChecks>
  insights: Record<string, HoldingReading>
  open: (owner: AssetOwner, position: AssetPosition) => void
}
function ShareNotice({ scope, importedAt }: Pick<Props, 'scope' | 'importedAt'>) {
  const { query } = useShareHistory()
  if (query.isPending) return null
  if (query.isError || query.data.latest_at !== importedAt) return <small>暫時無法比對本次股數</small>
  const changes = query.data.events.filter(e => e.imported_at === importedAt && (scope === 'both' || e.owner === scope))
  if (!changes.length) return null
  const [latest] = changes
  return <Link className="pa-changes" to={'/investments?view=history&owner=' + scope}>
    本次股數變動 {changes.length} 筆 · {latest.owner} {latest.symbol} {shares(latest.before)} → {shares(latest.after)}
    {changes.length > 1 && ' 等'} · 查看紀錄
  </Link>
}

function Coverage({ entries, currency }: { entries: Entry[]; currency: Currency }) {
  const rows = entries.filter(entry => entry.position.currency === currency)
  const complete = rows.filter(entry => entry.check?.close != null && entry.check.as_of)
  const dates = [...new Set(complete.map(e => e.check!.as_of))]
  if (!rows.length) return null
  return <span>{currency === 'TWD' ? '台股' : '美股'} {dates.length === 1 ? dates[0] : dates.length > 1 ? '收盤日不同' : '缺收盤價'}
    {' · '}已查 {complete.length} / {rows.length}</span>
}

function AlertRow({ entry, open }: { entry: Entry } & Pick<Props, 'open'>) {
  const { owner, position, check, reading, first } = entry
  const { element, reviewed } = useReadEvidence(first?.state === 'new' ? first.id : undefined)
  const description = first?.kind === 'event' || first?.kind === 'allocation' ? first.title :
    first?.detail || check?.gaps[0] || check?.status || '暫無這檔持股的資料'
  const fresh = first?.state === 'new' && !reviewed
  const label = first?.kind === 'exit' ? '已觸發退出條件' :
    first?.kind === 'event' ? (fresh ? '新消息' : '近期消息') : fresh ? '新變化' : '持續觀察'
  return <article className="pa-risk" ref={element}>
    <button type="button" onClick={() => open(owner, position)}>
      <b>{owner}&ensp;{reading?.name !== position.symbol && reading?.name} {position.symbol}</b>
      <span className={first?.kind === 'exit' ? 'pa-triggered' : 'pa-risk-label'}>{label}</span>
      <span className="pa-description">{description}</span>
      <ChevronRight size={15} aria-hidden="true" />
    </button>
  </article>
}

export function Attention({ summaries, scope, query, importedAt, insights, open }: Props) {
  const client = useQueryClient()
  const [expanded, setExpanded] = useState(false)
  // Keep the list steady while reading. Fold viewed headlines on the next visit.
  const [seen] = useState(readEvidenceIds)
  const accounts = scope === 'both' ? [summaries.CCC, summaries.YA] : [summaries[scope]]
  const entries = accounts.flatMap(({ positions, owner }) => positions.map(position => {
    const key = holdingKey(owner, position)
    const check = query.checks[key]
    const items = check ? observations(check) : []
    const first = items.find(item => item.kind !== 'event' || !seen.includes(item.id)) ?? items[0]
    return { position, owner, check, reading: insights[key], first }
  }))
  const priority = (entry: Entry) => entry.first ? checkPriority(entry.first) : 4
  const gaps = entries.filter(e => !e.check || e.check.gaps.length)
  const flagged = entries.filter(e => e.check && needsAttention(e.check) && e.first?.kind !== 'gap')
    .sort((a, b) => priority(a) - priority(b) || b.position.weight - a.position.weight)
  const fresh = ({ first }: Entry) => first?.state === 'new' && (first.kind !== 'event' || !seen.includes(first.id))
  const exits = flagged.filter(e => e.first?.kind === 'exit')
  const changes = flagged.filter(e => e.first?.kind !== 'exit' && fresh(e))
  const highlights = [...exits, ...changes.slice(0, Math.max(0, 3 - exits.length))]
  const rest = flagged.filter(e => !highlights.includes(e))
  const more = rest.filter(fresh).length
  const show = (entry: Entry) => <AlertRow key={holdingKey(entry.owner, entry.position) + ':' + entry.first?.id}
    entry={entry} open={open} />
  return <section className="pa-attention" aria-label="持股動態">
    <div className="pa-risk-head">
      <h2>持股動態</h2>
      {!query.isPending && !query.isError && !query.mismatch && accounts.map(({ owner }) => {
        const owned = entries.filter(e => e.owner === owner)
        return <small key={owner}>{scope === 'both' && owner}
          <Coverage entries={owned} currency="TWD" /><Coverage entries={owned} currency="USD" />
        </small>
      })}
      <ShareNotice scope={scope} importedAt={importedAt} />
    </div>
    {query.isError || query.mismatch ? <p role="alert">持股資料{query.mismatch ? '與快照版本不同' : '暫時無法讀取'}，暫停判讀。
      <button type="button" onClick={() => void client.invalidateQueries({ queryKey: ['personal-assets'] })}>重新讀取</button>
    </p> : query.isPending ? <p role="status">正在比對最近收盤…</p> : <>
      {highlights.map(show)}
      {!flagged.length && !gaps.length && <p>{entries.length ? '目前未見價格或配置警訊。' : '目前無持股。'}</p>}
      {!!rest.length && <details onToggle={event => setExpanded(event.currentTarget.open)}>
        <summary>{more ? '還有 ' + more + ' 筆新變化 · ' : ''}
          查看{highlights.length ? '其他' : '持續追蹤的'} {rest.length} 筆動態</summary>
        {expanded && rest.map(show)}
      </details>}
      {!!gaps.length && <details className="pa-incomplete">
        <summary>{gaps.length} 筆持股有資料缺口</summary>
        {gaps.map(({ owner, position, check }) => <p key={holdingKey(owner, position)}>
          {owner} {position.symbol} · {check?.gaps.join(' ') || '未取得持股資料。'}
        </p>)}
      </details>}
    </>}
  </section>
}
