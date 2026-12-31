import { useEffect, useRef, useState } from 'react'
import type { AssetScope } from '../portfolio/assetScope'
import { useDeskScope } from '../../workspace/scope'
import { number, pct } from '../strategies/timeline/timeline'
import { BreakoutForward } from './BreakoutForward'
import { BreakoutTrades } from './BreakoutTrades'
import { useBreakoutHistory, type History, type Report } from './breakout'
import { errorText, scopeName } from './ideaFeed'
import './Breakout.css'

type Stock = { code: string; name: string }

function Results({ report }: { report: Report }) {
  const skipped = report.trades.filter(t => t.status === 'skipped').length
  return <>
    <dl className="bo-outcomes">
      <div><dt>扣成本後報酬</dt><dd>{pct(report.total_return)}</dd></div>
      <div><dt>最大回撤</dt><dd>{pct(report.max_drawdown == null ? null : -report.max_drawdown)}</dd></div>
      <div><dt>訊號 / 未買入</dt><dd>{report.signal_count} / {skipped}</dd></div>
      <div><dt>完整買賣</dt><dd>{report.closed_count} 筆</dd></div>
    </dl>
  </>
}

function Review({ data }: { data: History }) {
  const { report, costs, periods, warnings } = data
  const [index, setIndex] = useState(0)
  const chosen = [report, ...periods][index] ?? report
  return <>
    {warnings.length > 0 && <p className="close-warn">全期檢查 · {warnings.join(' ')}</p>}
    {periods.length > 0 && <div className="bo-nav" role="group" aria-label="模擬時段">
      {['全期', '前半段', '後半段'].map((label, i) =>
        <button type="button" key={label} aria-pressed={index === i} onClick={() => setIndex(i)}>{label}</button>)}
      <small>兩段各從相同本金開始，分段結果只供比較。</small>
    </div>}
    <p>{chosen.start} 至 {chosen.end}&emsp;本金 {number(chosen.capital)} 元 · {data.capital_note}</p>
    <Results report={chosen} />
    <BreakoutTrades report={chosen} name={data.name} key={index}/>
    <p>期末資產 {number(chosen.equity)} 元，含尚未賣出的持股。手續費 {number(chosen.fees)} 元、交易稅 {number(chosen.taxes)} 元。
      {chosen.closed_count > 0 && '已賣出的交易勝率 ' + pct(chosen.win_rate) + '。'}</p>
    {index > 0 && !!(chosen.missing_days || chosen.unchecked_days || chosen.volume_conflicts) && <p className="close-warn">
      本段缺 {chosen.missing_days} 天日線，{chosen.unchecked_days} 天無法檢查退出，{chosen.volume_conflicts} 筆成交超過全日量。
    </p>}
    <div className="bo-nav bo-costs"><b>全期滑價比較</b>
      {costs.map(c => <span key={c.slippage_bps}>單邊 {c.slippage_bps / 100}%&emsp;<b>{pct(c.total_return)}</b></span>)}
    </div>
    {!!chosen.market_groups?.length && <details>
      <summary>不同市況下的交易結果</summary>
      <p>用訊號當天的 0050 收盤價和 20 個交易日前比較。只統計已賣出、無退出缺口且成交量足夠的模擬，筆數少時僅供查閱。</p>
      {chosen.market_groups.map(g => <p key={g.label}><b>{g.label}</b>&emsp;已賣出 {g.closed_count} 筆&emsp;單筆平均 {pct(g.mean_return)}&emsp;單筆最低 {pct(g.worst_return)}</p>)}
    </details>}
  </>
}

function HistoryPanel({ code, owner }: { code: string; owner: AssetScope }) {
  const [years, change] = useState(3)
  const [version, select] = useState<string>()
  const study = useBreakoutHistory(code, owner, years, version)
  const data = study.data
  return <>
    <div className="bo-nav" role="group" aria-label="回測年數">
      {[1, 3, 5].map(n => <button type="button" key={n} aria-pressed={years === n}
        onClick={() => { change(n); select(undefined) }}>近 {n} 年</button>)}
      {version && <button type="button" onClick={() => select(undefined)}>回最新行情</button>}
    </div>
    <details className="bo-rule">
      <summary>突破前 20 日高點、量達 1.5 倍 · 每次用現金 10%</summary>
      <p>收盤突破前 20 日高點，量達前 20 日均量的 1.5 倍。次一交易日開盤高於突破價且不超過訊號收盤的 101% 才買入整數股。收盤跌破前 10 日低點，下一交易日開盤賣出。</p>
      <small>單股模擬 · 預設零滑價 · 不含事件篩選、今日排名或手動試算預算 · 不下單</small>
    </details>
    {study.isPending ? <p role="status">正在核對日線與逐筆買賣…</p> : study.isError ?
      <p role="alert">{errorText(study.error)} <button type="button" onClick={() => void study.refetch()}>重試回測</button></p>
      : data && <>
        <Review key={data.data_version} data={data}/>
        <details className="bo-inputs">
          <summary>資料來源與回測版本</summary>
          <p>{/^https:\/\//.test(data.source) ? <a href={data.source} target="_blank" rel="noopener noreferrer">
            {data.market === 'OTC' ? '櫃買中心' : '證交所'}日線 ↗</a> : data.source}&emsp;截至 {data.as_of}</p>
          <p>規則 {data.version}&emsp;行情 {data.data_version.slice(0, 8)}</p>
          {!version && data.prior && <div className="bo-nav">
            <button type="button" onClick={() => select(data.prior?.data_version)}>用上次行情重算</button>
            <small>沿用本次本金，行情截至 {data.prior.as_of}</small>
          </div>}
        </details>
      </>}
  </>
}

function StudyDialog({ stock, owner, close }: { stock: Stock; owner: AssetScope; close: () => void }) {
  const ref = useRef<HTMLDialogElement>(null)
  const [history, showHistory] = useState(true)
  useEffect(() => { ref.current?.showModal() }, [])
  return <dialog ref={ref} className="bo-dialog" aria-label={stock.code + ' 放量突破驗證'}
    onClose={close} onClick={e => { if (e.target === e.currentTarget) ref.current?.close() }}>
    <div className="bo-body">
      <div className="bo-row bo-title">
        <h2>{stock.name} {stock.code} <small>放量突破 · {scopeName(owner)}</small></h2>
        <button type="button" aria-label="關閉放量突破驗證" onClick={() => ref.current?.close()}>關閉</button>
      </div>
      <div className="bo-nav bo-tabs">
        <button type="button" aria-pressed={history} onClick={() => showHistory(true)}>同條件回測</button>
        <button type="button" aria-pressed={!history} onClick={() => showHistory(false)}>後續追蹤</button>
      </div>
      {history ? <HistoryPanel code={stock.code} owner={owner} /> : <BreakoutForward code={stock.code}/>}
    </div>
  </dialog>
}

export function BreakoutStudy({ stock, owner, label }: { stock: Stock; owner: AssetScope; label?: string }) {
  const [open, setOpen] = useState(false)
  return <>
    <button type="button" className={label ? 'ghost-button' : 'primary-button'}
      aria-haspopup="dialog" onClick={() => setOpen(true)}>{label ?? '同條件回測'}</button>
    {open && <StudyDialog stock={stock} owner={owner} close={() => setOpen(false)} />}
  </>
}

export function ForwardArchive() {
  const [stock, select] = useState<Stock>()
  const { scope } = useDeskScope()
  return <>
    <BreakoutForward onStudy={select}/>
    {stock && <StudyDialog stock={stock} owner={scope} close={() => select(undefined)} />}
  </>
}
