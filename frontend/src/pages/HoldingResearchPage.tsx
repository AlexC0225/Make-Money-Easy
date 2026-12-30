import { ArrowLeft, ChevronDown } from 'lucide-react'
import { Link, useSearchParams } from 'react-router-dom'
import { ResearchReport } from '../components/ResearchReport'
import { formatPercent } from '../lib/format'
import { holdingKey, useHoldingInsights } from '../lib/holdingInsights'
import { useAccountAssets } from '../lib/holdingResearch'
import type { AssetOwner, AssetPosition, AssetSummary } from '../types/personalAssets'
import './HoldingResearchPage.css'

const owners = ['CCC', 'YA'] as const
const shares = new Intl.NumberFormat('zh-TW', { maximumFractionDigits: 20 })
const amount = new Intl.NumberFormat('zh-TW', { maximumFractionDigits: 2 })
type Target = Pick<AssetPosition, 'currency' | 'symbol'>
const positionId = (p: Target) => p.currency + ':' + p.symbol

type SelectionProps = {
  account: AssetSummary
  importedAt: string
  selection: string
  onSelect: (position: AssetPosition) => void
}

function HoldingSelection({ account, importedAt, selection, onSelect }: SelectionProps) {
  const { owner, positions } = account
  const { insights } = useHoldingInsights(importedAt)
  const position = positions.find(p => positionId(p) === selection)
  if (!positions.length) return <p role="status">{owner} 目前沒有持股。</p>

  return <>
    <div className="hrp-overview">
      <div className="hrp-stock">
        <select aria-label="研究標的" value={position ? selection : ''} onChange={event => {
          const target = positions.find(p => positionId(p) === event.target.value)
          if (target) onSelect(target)
        }}>
          {!position && <option disabled value="">選擇持股</option>}
          {positions.map(p => {
            const name = insights[holdingKey(owner, p)]?.name
            return <option key={positionId(p)} value={positionId(p)}>
              {name && name !== p.symbol ? name + ' ' : ''}{p.symbol} · {p.currency === 'TWD' ? '台股' : '美股'}
            </option>
          })}
        </select>
        <ChevronDown size={19} aria-hidden="true" />
      </div>
      {position && <div className="hrp-numbers">
        <span>{owner} · {shares.format(position.shares)} 股</span>
        <span>市值 {amount.format(position.value_twd)} TWD</span>
        <span>占總資產 {account.total_twd > 0 ? formatPercent(position.weight) : '—'}</span>
      </div>}
    </div>
    {position ? <ResearchReport key={holdingKey(owner, position) + ':' + importedAt}
      owner={owner} position={position} importedAt={importedAt} mode="page" />
      : <p role="status">{selection
        ? `${owner} 目前沒有這筆持股。請選擇其他標的，或切換帳戶。`
        : '請選擇要研究的持股。'}</p>}
  </>
}

export function HoldingResearchPage() {
  const [params, setParams] = useSearchParams()
  const assets = useAccountAssets()
  const snapshot = assets.data?.snapshot
  const owner = owners.find(o => o === params.get('owner'))
  const currency = params.get('currency')
  const symbol = params.get('symbol')
  const selected: Target | null = (currency === 'TWD' || currency === 'USD') && symbol ? { currency, symbol } : null

  // Research has its own account selection. The overview retains its previous scope, including 一起.
  function open(next: AssetOwner, position: Target | null) {
    const target = new URLSearchParams({ view: 'holding', owner: next })
    if (position) {
      target.set('currency', position.currency)
      target.set('symbol', position.symbol)
    }
    setParams(target, { replace: true })
  }

  return <section className="hrp" aria-labelledby="hrp-title">
    <div className="hrp-nav">
      <div className="hrp-path">
        <Link to="/investments" aria-label="返回資產總覽"><ArrowLeft size={15} />資產總覽</Link>
        <h1 id="hrp-title">持股研究</h1>
      </div>
      <div className="hrp-owners" role="group" aria-label="選擇持有計畫">
        {owners.map(o => <button type="button" key={o} aria-pressed={o === owner}
          onClick={() => open(o, selected)}>{o}</button>)}
      </div>
    </div>
    {assets.isError ? <div role="alert" className="hrp-notice">無法核對目前持股。
      <button type="button" disabled={assets.isFetching} onClick={() => void assets.refetch()}>重新讀取</button>
    </div> : assets.isPending ? <p role="status">正在核對目前持股…</p>
      : !snapshot ? <p role="status">請先在資產總覽匯入持股。</p>
      : !owner ? <p role="status">請選擇 CCC 或 YA 查看持有計畫。</p>
      : <>
        {assets.data?.stale && <p className="hrp-notice">持股快照已過期，股數及市值以最後一次匯入為準。</p>}
        <HoldingSelection account={snapshot.summaries[owner]} importedAt={snapshot.imported_at}
          selection={selected ? positionId(selected) : ''}
          onSelect={p => open(owner, p)} />
      </>}
  </section>
}
