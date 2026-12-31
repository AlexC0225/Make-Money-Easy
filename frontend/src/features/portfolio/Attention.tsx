import { useReadEvidence } from '../../workspace/readEvidence'
import { useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { checkPriority, statusText, type HoldingCheck, type useHoldingChecks } from '../holdings/holdingChecks'
import { holdingKey, rules, type HoldingReading } from '../holdings/holdingInsights'
import { useSavePlan } from '../holdings/holdingPlan'
import { shares, useShareHistory } from './shareHistoryData'
import type { AssetScope } from './assetScope'
import type { AssetOwner, AssetPosition, AssetSummary, Currency } from './assetTypes'
import './Attention.css'

type Entry = {
  owner: AssetOwner
  position: AssetPosition
  check?: HoldingCheck
  reading?: HoldingReading
}
type Props = {
  scope: AssetScope
  summaries: Record<AssetOwner, AssetSummary>
  importedAt: string
  query: ReturnType<typeof useHoldingChecks>
  insights: Record<string, HoldingReading>
  open: (owner: AssetOwner, position: AssetPosition, edit?: boolean) => void
}
const num = new Intl.NumberFormat('zh-TW', { maximumFractionDigits: 4 })

function ShareNotice({ scope, importedAt }: Pick<Props, 'scope' | 'importedAt'>) {
  const { query } = useShareHistory()
  const data = query.data
  const ready = !query.isError && data?.latest_at === importedAt
  const pending = ready ? data.events.filter(e => e.annotation === '待確認' && (scope === 'both' || e.owner === scope)) : []
  const latest = pending[0]
  return <Link className="pa-changes" to={'/investments?view=history&owner=' + scope}>
    {latest && <span>{latest.owner} · {latest.symbol}&ensp;{shares(latest.before)} → {shares(latest.after)}&ensp;</span>}
    {!ready && !query.isPending ? '股數紀錄待核對' : '核對股數異動'}{pending.length ? ' (' + pending.length + ')' : ''} →
  </Link>
}

function Coverage({ entries, currency }: { entries: Entry[]; currency: Currency }) {
  const rows = entries.filter(entry => entry.position.currency === currency)
  const complete = rows.filter(entry => entry.check?.close != null && entry.check.as_of)
  const dates = [...new Set(complete.map(e => e.check!.as_of))]
  if (!rows.length) return null
  return <span>{currency === 'TWD' ? '台股' : '美股'} {dates.length === 1 ? dates[0] : dates.length > 1 ? '收盤日不同' : '待核對'}
    {' · '}已查 {complete.length} / {rows.length}</span>
}

function priority({ check }: Entry) {
  return check?.items.length ? Math.min(...check.items.map(checkPriority)) : !check || check.gaps.length ? 4 : 7
}

function AlertRow({ entry, open, importedAt }: { entry: Entry } & Pick<Props, 'open' | 'importedAt'>) {
  const { owner, position, check, reading } = entry
  const save = useSavePlan(owner, position)
  const [first] = [...(check?.items ?? [])].sort((a, b) => checkPriority(a) - checkPriority(b))
  const { element, reviewed } = useReadEvidence(first?.state === 'new' ? first.id : undefined)
  const state = reviewed ? 'ongoing' : first?.state
  const rule = check?.exit_rule
  const matched = reading && check && (reading.version ?? null) === check.plan_version
  const plan = matched ? reading.plan : undefined
  const showRule = rule || (check?.close != null && check.support10 != null && check.close < check.support10)
  const price = check?.close != null && (first?.kind === 'price' || first?.kind === 'exit')
  const evidence = !price ? first?.kind === 'event' ? first.title : first?.kind === 'plan' && plan?.review
    ? '下次檢查　' + plan.review : first?.detail ?? check?.gaps[0] ?? '尚無法核對這筆持股。'
    : [
        '收盤 ' + num.format(check.close!),
        check.support10 != null && '前 10 日低點 ' + num.format(check.support10),
        check.support20 != null && '前 20 日低點 ' + num.format(check.support20),
        check.sma200 != null && '200 日均線 ' + num.format(check.sma200),
      ].filter(Boolean).join('，')
  return <article className="pa-risk" ref={element}>
    <div className="pa-risk-info">
      <button type="button" onClick={() => open(owner, position)}>{owner}&ensp;{reading?.name} {position.symbol}</button>
      <span className={check?.exit_status === 'triggered' ? 'pa-triggered' : ''}>
        {statusText(check)}{first?.kind === 'price' && check?.exit_status === 'unconfirmed' ? ' · 未設定退出規則' : ''}
      </span>
      <small>{state === 'new' ? '本次變化' : state === 'ongoing' ? '持續留意' : '待核對'} {first?.as_of?.slice(0, 10)}</small>
    </div>
    <p>{evidence}{price && first?.kind === 'price' && <> · {first.title}</>}{price && check.impact_estimate != null &&
      <> · 以目前股數估算 {position.currency} {check.impact_estimate > 0 ? '+' : ''}{num.format(check.impact_estimate)}</>}</p>
    <div className="pa-risk-actions">
      {showRule && plan && <button type="button" disabled={save.isPending} onClick={() =>
        save.mutate({ plan: { ...plan, exit_rule: rule ? null : 'low10' }, importedAt, version: reading?.version })}>
        {rule ? '移除個人規則' : '確認採用前 10 日低點'}
      </button>}
      {rule && <small>已設定收盤低於{rules[rule]}</small>}
      {matched && <button type="button" onClick={() => open(owner, position, true)}>{rule ? '編輯計畫' : '設定退出條件'}</button>}
      <button type="button" onClick={() => open(owner, position)}>核對持股 →</button>
    </div>
    {save.error && <p role="alert">{save.error.message} 請重新核對計畫。</p>}
  </article>
}

export function Attention({ summaries, scope, query, importedAt, insights, open }: Props) {
  const client = useQueryClient()
  const [expanded, setExpanded] = useState(false)
  const accounts = scope === 'both' ? [summaries.CCC, summaries.YA] : [summaries[scope]]
  const entries = accounts.flatMap(({ positions, owner }) => positions.map(position => {
    const key = holdingKey(owner, position)
    return { position, owner, check: query.checks[key], reading: insights[key] }
  }))
  const flagged = entries.filter(e => !e.check || e.check.items.length || e.check.level !== 'normal')
    .sort((a, b) => priority(a) - priority(b) || b.position.weight - a.position.weight)
  const unresolved = entries.filter(e => !e.check || e.check.gaps.length)
  const show = (entry: Entry) => <AlertRow key={holdingKey(entry.owner, entry.position) + ':' + entry.check?.plan_version}
    {...{ entry, open, importedAt }} />
  return <section className="pa-attention" aria-label="需要留意">
    <div className="pa-risk-head">
      <h2>需要留意</h2>
      {!query.isPending && !query.isError && !query.mismatch && accounts.map(({ owner }) => {
        const owned = entries.filter(e => e.owner === owner)
        return <small key={owner}>{scope === 'both' && owner}
          <Coverage entries={owned} currency="TWD" /><Coverage entries={owned} currency="USD" />
        </small>
      })}
      <ShareNotice scope={scope} importedAt={importedAt} />
    </div>
    {query.isError || query.mismatch ? <p role="alert">持股檢查{query.mismatch ? '與快照版本不同' : '暫時無法讀取'}，暫停判讀。
      <button type="button" onClick={() => void client.invalidateQueries({ queryKey: ['personal-assets'] })}>重新核對</button>
    </p> : query.isPending ? <p role="status">正在核對持股與最近收盤…</p> : <>
      {!!unresolved.length && <p className="pa-incomplete">{unresolved.length} 筆持股尚有資料缺口，僅列可核對的資訊。</p>}
      {!flagged.length && <p>{entries.length ? '目前未見價格或配置警訊。公開資料可能遺漏事件。' : '目前無持股。'}</p>}
      {flagged.slice(0, 3).map(show)}
      {flagged.length > 3 && <details open={expanded} onToggle={event => setExpanded(event.currentTarget.open)}>
        <summary>其餘 {flagged.length - 3} 筆待核對持股</summary>
        {expanded && flagged.slice(3).map(show)}
      </details>}
    </>}
  </section>
}
