import { useState } from 'react'
import type { AssetOwner, AssetPosition } from '../portfolio/assetTypes'
import { rules } from './holdingInsights'
import { responses, usePlanVersions } from './holdingPlan'

const date = new Intl.DateTimeFormat('zh-TW', { timeZone: 'Asia/Taipei', dateStyle: 'short', timeStyle: 'medium', hourCycle: 'h23' })

export function PlanVersions({ owner, position, current }: {
  owner: AssetOwner; position: AssetPosition; current?: string
}) {
  const [open, setOpen] = useState(false)
  const { data, isError, isPending, refetch } = usePlanVersions(owner, position, open)
  return <details className="hd-versions" onToggle={e => setOpen(e.currentTarget.open)}>
    <summary>查看計畫版本</summary>
    {open && (isError ? <p role="alert">無法取得版本。<button type="button" onClick={() => void refetch()}>重試</button></p> :
      isPending ? <p role="status">讀取中…</p> : !data?.versions.length ? <p>尚無已儲存的計畫。</p> :
        data.versions.map(({ plan, version }) => <section key={version}>
          <b>{current === version ? '使用中' : '歷史版本'} · <time dateTime={version}>{date.format(new Date(version))}</time></b>
          <p>{plan.exit_rule ? '收盤低於' + rules[plan.exit_rule] : '只提醒'}
            {plan.exit_rule && plan.response && ' · ' + responses[plan.response]}</p>
          {!!plan.reasons.length && <p>{plan.reasons.join('、')}</p>}
          {plan.thesis && <p>{plan.thesis}</p>}
          {plan.review && <p>下次檢查&ensp;{plan.review}</p>}
          {plan.invalidation && <p>失效條件&ensp;{plan.invalidation}</p>}
        </section>))}
  </details>
}
