import { useEffect, useRef, useState } from 'react'
import { tapeLink } from '../intraday/session'
import { Link } from 'react-router-dom'
import { ArrowUpRight, ChevronLeft, ChevronRight, X } from 'lucide-react'
import type { AssetOwner, AssetPosition } from '../portfolio/assetTypes'
import type { AssetScope } from '../portfolio/assetScope'
import { holdingKey, rules, useHoldingInsights, type ExitRule, type HoldingPlan, type HoldingReading } from './holdingInsights'
import { useSavePlan } from './holdingPlan'
import { PlanVersions } from './PlanVersions'
import { ResearchReport } from './ResearchReport'
import './HoldingDrawer.css'

type Subject = { owner: AssetOwner; position: AssetPosition }
type Props = Subject & {
  scope: AssetScope
  importedAt: string
  editing: boolean
  onClose: () => void
  onEdit: (state: boolean) => void
  previous?: () => void
  next?: () => void
}
const categories = ['基本面', '產業', '事件', '動能', '技術面', '其他']
const responses = [
  ['exit', '全數退出', '檢查這筆持倉是否符合你原定的退出條件。'],
  ['trim', '部分減碼，保留核心部位', '先檢視非核心部位，減碼數量由你決定。'],
  ['hold', '繼續持有', '持續跟進持有理由，保留技術提醒。'],
] as const
const number = (value: number) => value.toLocaleString('zh-TW', { maximumFractionDigits: 10 })

function PlanFields({ owner, position, reading, importedAt }: Subject & { reading: HoldingReading; importedAt: string }) {
  // Keep the revision with the form to avoid overwriting changes from another tab.
  const [original, setOriginal] = useState(() => ({ importedAt, version: reading.version }))
  const [plan, setPlan] = useState<HoldingPlan>(() => reading.plan?.exit_rule ? reading.plan : {
    reasons: [], thesis: '', review: '', invalidation: '', ...reading.plan, response: null,
  })
  const save = useSavePlan(owner, position)
  const empty = !original.version && !plan.exit_rule && !plan.reasons.length &&
    !plan.thesis.trim() && !plan.review.trim() && !plan.invalidation.trim()
  function change(fields: Partial<HoldingPlan>) {
    save.reset()
    setPlan(current => ({ ...current, ...fields }))
  }
  return <form onSubmit={event => {
    event.preventDefault()
    if (!empty && !save.isPending) save.mutate({ plan: plan.exit_rule ? plan : { ...plan, response: null }, ...original }, {
      onSuccess: result => {
        setPlan(result.plan)
        setOriginal(previous => ({ ...previous, version: result.version }))
      },
    })
  }}>
    <fieldset disabled={save.isPending}>
      <section className="hd-part">
        <div className="hd-line"><h3>持有筆記</h3><small>全部選填</small></div>
        <label>持有理由<textarea value={plan.thesis} rows={3} maxLength={600} placeholder="簡單記下想法，留空也會收到提醒" onChange={e => change({ thesis: e.target.value })} /></label>
      </section>
      <details className="hd-extra" open={!!(reading.plan?.reasons.length || reading.plan?.review || reading.plan?.invalidation)}>
        <summary>分類與追蹤條件</summary>
        <div className="hd-part">
          <small>買入理由，可複選</small>
          <div className="hd-tags">{categories.map(reason => {
            const chosen = plan.reasons.includes(reason)
            return <button type="button" key={reason} aria-pressed={chosen} onClick={() =>
              change({ reasons: chosen ? plan.reasons.filter(v => v !== reason) : [...plan.reasons, reason] })}>{reason}</button>
          })}</div>
          <label>下次檢查<input maxLength={300} value={plan.review} placeholder="例如下一次財報的毛利變化" onChange={e => change({ review: e.target.value })} /></label>
          <label>失效條件<input maxLength={300} value={plan.invalidation} placeholder="什麼情況會讓你改變看法？" onChange={e => change({ invalidation: e.target.value })} /></label>
        </div>
      </details>
      <details className="hd-extra" open={!!reading.plan?.exit_rule}>
        <summary>個人退出條件<span>{plan.exit_rule ? '收盤低於' + rules[plan.exit_rule] : '只提醒'}</span></summary>
        <div className="hd-part">
          <label>個人退出條件
            <select value={plan.exit_rule ?? ''} onChange={e => change({ exit_rule: (e.target.value || null) as ExitRule | null })}>
              <option value="">只提醒，不判定退出</option>
              {Object.entries(rules).map(([value, label]) => <option key={value} value={value}>收盤低於{label}</option>)}
            </select>
          </label>
          {plan.exit_rule && <>
            <small>僅套用於 {owner} 的 {position.symbol}。前期低點不含當天，均線含當天。資料不足會暫停判讀。</small>
            <div role="radiogroup" aria-labelledby="hd-response-title" className="hd-responses">
              <div className="hd-line"><h3 id="hd-response-title">觸發時的打算（選填）</h3>
                {plan.response && <button type="button" onClick={() => change({ response: null })}>清除選擇</button>}
              </div>
              {responses.map(([value, label, hint]) => <label key={value} className="hd-option">
                <input type="radio" name="response" checked={plan.response === value} onChange={() => change({ response: value })} />
                <span>{label}<small>{hint}</small></span>
              </label>)}
            </div>
          </>}
        </div>
      </details>
    </fieldset>
    <PlanVersions owner={owner} position={position} current={reading.version} />
    <footer>
      {save.error && <p role="alert">{save.error.message} 請關閉後重新檢查資料。</p>}
      {save.isSuccess && <p role="status">已儲存至 {owner} 的持有計畫。</p>}
      <div className="hd-line"><small>只記錄計畫，不會下單。</small>
      <button type="submit" className="hd-save" disabled={save.isPending || empty}>
        {save.isPending ? '儲存中…' : (plan.exit_rule ?? null) === (reading.plan?.exit_rule ?? null)
          ? '儲存計畫' : plan.exit_rule ? '確認條件並儲存計畫' : '移除條件並儲存計畫'}
      </button></div>
    </footer>
  </form>
}

export function HoldingDetails({ scope, owner, position, importedAt, editing, onEdit, onClose, previous, next }: Props) {
  const dialog = useRef<HTMLDialogElement>(null)
  const { time, insights, loading, failed, refetch } = useHoldingInsights(importedAt)
  const reading = insights[holdingKey(owner, position)]
  const full = new URLSearchParams({ view: 'holding', owner, currency: position.currency, symbol: position.symbol })
  useEffect(() => {
    const element = dialog.current!
    const desktop = window.matchMedia('(min-width: 1080px)')
    const present = () => {
      element.close()
      if (desktop.matches && !editing) element.show()
      else element.showModal()
    }
    present()
    desktop.addEventListener('change', present)
    return () => {
      desktop.removeEventListener('change', present)
      element.close()
    }
  }, [editing])
  useEffect(() => {
    function escape(event: KeyboardEvent) {
      if (event.key === 'Escape' && !document.querySelector('dialog:modal') && !event.defaultPrevented) onClose()
    }
    window.addEventListener('keydown', escape)
    return () => window.removeEventListener('keydown', escape)
  }, [onClose])
  useEffect(() => {
    dialog.current?.scrollTo(0, 0)
  }, [editing, owner, position.symbol, position.currency])
  return <dialog ref={dialog} className="hd-drawer" aria-labelledby="hd-title" onCancel={onClose}
    onClick={e => { if (e.target === dialog.current && e.clientX < e.currentTarget.getBoundingClientRect().left) onClose() }}>
    <header className="hd-line">
      <h2 id="hd-title">{reading?.name && reading.name !== position.symbol && reading.name + ' '}{position.symbol}
        <small>{owner} · {position.currency === 'USD' ? '美股' : '台股'}</small>
      </h2>
      <div className="hd-nav">
        {editing ? <button type="button" onClick={() => onEdit(false)}>返回研究</button> : <>
          <Link to={tapeLink(position.symbol, position.currency, scope)}>盤中看盤</Link>
          <Link to={'/investments?' + full}>完整研究 <ArrowUpRight size={15} /></Link>
          {(previous || next) && <>
            <button type="button" aria-label="上一檔" disabled={!previous} onClick={previous}><ChevronLeft size={18} /></button>
            <button type="button" aria-label="下一檔" disabled={!next} onClick={next}><ChevronRight size={18} /></button>
          </>}
        </>}
        <button type="button" aria-label="關閉持股檢視" onClick={onClose}><X size={20} /></button>
      </div>
    </header>
    <section className="hd-part">
      <div className="hd-line">
        <span>股數<b>{number(position.shares)}</b></span>
        <span>市值 · TWD<b>{number(Math.round(position.value_twd))}</b></span>
        <span>占總資產<b>{(position.weight * 100).toFixed(2)}%</b></span>
      </div>
    </section>
    {!editing ? <ResearchReport key={holdingKey(owner, position) + importedAt} mode="drawer" owner={owner}
      position={position} importedAt={importedAt} onEdit={() => onEdit(true)} /> :
      reading && time ? <PlanFields key={holdingKey(owner, position)} owner={owner} position={position}
        reading={reading} importedAt={time} /> :
      loading ? <p role="status">正在查核持有計畫…</p> : <p role="alert">{failed ? '無法取得持有計畫。' : '快照已更新，請重新檢查持股。'}
        <button type="button" onClick={() => void refetch()}>重試</button></p>}
  </dialog>
}
