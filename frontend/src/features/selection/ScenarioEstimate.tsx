import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { request } from '../../api/client'
import { useAccountAssets } from '../holdings/holdingResearch'
import { useDeskScope } from '../../workspace/scope'
import { errorText, money, scopeName, stamp, type Idea, type Simulation } from './ideaFeed'

type ExecutableCase = Idea & { scenario: NonNullable<Idea['scenario']> }

function Estimate({ idea, cash, imported, refresh }: {
  idea: ExecutableCase; cash: number; imported: string; refresh: () => void
}) {
  const { scenario, currency } = idea
  const { scope } = useDeskScope()
  const [budget, setBudget] = useState(String(Math.floor(cash * 10) / 100))
  const [price, setPrice] = useState(String(idea.facts?.price ?? ''))
  const opening = Number(price)
  const invalid = !(opening > scenario.floor && opening <= scenario.ceiling && opening >= .001)
  const amount = Number(budget)
  const valid = !invalid && amount > 0 && amount <= 1e12
  const estimate = useQuery({
    queryKey: ['desk-sizing', scope, imported, currency, cash, amount, opening],
    queryFn: ({ signal }) => request<Simulation>('/desk/scenario', {
      method: 'POST', signal, cache: 'no-store',
      body: JSON.stringify({ owner: scope, currency, budget: amount, price: opening, expected_cash: cash }),
    }),
    enabled: valid, retry: false, gcTime: 0,
  })
  const data = estimate.data
  return <div className="idea-sizing">
    <div className="idea-controls">
      <label>預算 · {currency}<input type="number" inputMode="decimal" min="0" step="any" value={budget}
        onChange={e => setBudget(e.target.value)} /></label>
      <label>假設開盤 · {currency}<input type="number" inputMode="decimal" min="0" step="any" value={price}
        onChange={e => setPrice(e.target.value)} /></label>
      <div><small>{scopeName(scope)} · {stamp(imported)} 匯入</small>
        <p>現金 {money(cash)} {currency}</p></div>
    </div>
    <div aria-live="polite">
      {!valid ? <p className="close-warn">{invalid ? '開盤價缺漏或超出區間，放棄本次情境。' : '請輸入有效預算。'}</p>
        : estimate.isError ? <p role="alert">{errorText(estimate.error)} <button type="button" onClick={refresh}>重新核對現金</button></p>
        : data && data.context.imported_at !== imported ? <p>同步時間已改變。 <button type="button" onClick={refresh}>重新核對現金</button></p>
        : data ? <>
          <dl className="idea-numbers">
            <div><dt>可用預算</dt><dd>{money(data.budget)}</dd></div>
            <div><dt>模擬股數</dt><dd>{money(data.quantity)} 股</dd></div>
            <div><dt>手續費</dt><dd>{money(data.fee)}</dd></div>
            <div><dt>含費占用</dt><dd>{money(data.cost)}</dd></div>
            <div><dt>試算後現金</dt><dd>{money(data.remaining)}</dd></div>
          </dl>
          {!data.quantity && <p className="close-warn">預算不足以買入一股，現金不變。</p>}
          {amount > cash && <p>預算大於可用現金，已按現金上限試算。</p>}
          <small>預設用同幣別現金 10%，整數股、零滑價、買進費率 {money(data.fee_rate * 100)}%
            {currency === 'TWD' ? '，最低 1 元' : '，未計券商其他費用'}。不換匯，未計賣出成本。</small>
        </> : <p>核對現金中…</p>}
    </div>
  </div>
}

function AccountEstimate({ idea }: { idea: ExecutableCase }) {
  const assets = useAccountAssets()
  const { owners } = useDeskScope()
  const snapshot = assets.data?.snapshot
  const sync = assets.data?.sync
  const refresh = () => { void assets.refetch() }
  if (assets.isPending) return <p>讀取同幣別現金…</p>
  if (!snapshot || assets.isError || assets.data?.stale || sync?.failed || sync?.status === 'unknown') {
    return <p className="close-warn">尚無可核對的最新資產快照，暫停試算。 <button type="button" onClick={refresh}>重新核對現金</button></p>
  }
  const cash = owners.reduce((n, account) => n + snapshot.summaries[account].cash[idea.currency], 0)
  if (!Number.isFinite(cash) || cash <= 0) return <p>沒有可用的 {idea.currency} 現金，不挪用其他幣別。</p>
  return <Estimate key={snapshot.imported_at + cash} idea={idea} imported={snapshot.imported_at} cash={cash} refresh={refresh} />
}

export function ScenarioEstimate({ idea }: { idea: Idea }) {
  const { scenario } = idea
  return <section className="idea-section">
    <div className="idea-row"><h3>條件試算</h3><small>僅模擬，不下單</small></div>
    {scenario ? <>
      <p>只看{scenario.entry_date ? ' ' + scenario.entry_date + ' ' : '下一交易日'}開盤，需高於 <b>{money(scenario.floor)}</b> 且不超過 <b>{money(scenario.ceiling)} {idea.currency}</b>。缺價或超出區間就放棄。</p>
      <p>{scenario.exit} 目前參考值 {money(scenario.exit_reference)}。</p>
      {scenario.entry_status === 'elapsed' ? <p className="close-warn">已過原訂開盤，只能查看歷史驗證。</p>
        : scenario.entry_status === 'unknown' ? <p className="close-warn">交易日曆未確認，暫停試算。</p>
        : <AccountEstimate idea={{ ...idea, scenario }} />}
    </> : <p>{idea.state === 'lapsed' ? '原進場條件已失效。' : '尚無量價共同確認。'}先核對下一次更新，暫不推估股數。</p>}
  </section>
}
