import { ChevronLeft, ChevronRight, X } from 'lucide-react'
import { useQuery } from '@tanstack/react-query'
import { validationApi, type ValidationSample } from '../../../api/strategyValidation'
import { strategyReason } from '../strategyReasons'
import { Candles } from './Candles'
import { number, pct, price, type Event, type Position, type Timeline } from './timeline'

type Props = {
  jobId: string, strategy: string, index: number, sample: ValidationSample, data: Timeline, positions: Position[],
  item: Position, group?: Event[], onSelect: (p: Position, group?: Event[]) => void, close?: () => void
}

export function TradeReplay({ jobId, strategy, index, sample, data, positions, item, group, onSelect, close }: Props) {
  const saved = sample.replay
  const query = useQuery({
    queryKey: ['strategy-validation', 'replay', jobId, index],
    queryFn: () => validationApi.replay(jobId, index), enabled: saved == null, staleTime: 300000, retry: false,
  })
  const { buy, sell, rate, pnl } = item
  const bars = (saved ?? query.data)?.[buy.stock_code] ?? []
  const at = positions.indexOf(item)
  const signal = sample.days[item.from - 1]?.selected.find(s => s.code === buy.stock_code)
  const unchecked = sample.days.slice(item.from, item.to + 1).filter(d => d.unchecked_holdings.includes(buy.stock_code)).length
  const fees = buy.fee + buy.tax + (sell?.fee ?? 0) + (sell?.tax ?? 0)
  const slippage = (buy.slippage ?? 0) + (sell?.slippage ?? 0)
  const next = (delta: number) => {
    if (positions[at + delta]) onSelect(positions[at + delta])
  }
  return <section aria-label="交易回放" className="tl-replay">
    <div className="tl-flex tl-replay-head">
      <h3>交易回放</h3>
      <div className="tl-steps">{at + 1} / {positions.length}
        <button aria-label="上一筆交易" disabled={!at} onClick={() => next(-1)}><ChevronLeft size={16}/></button>
        <button aria-label="下一筆交易" disabled={at === positions.length - 1} onClick={() => next(1)}><ChevronRight size={16}/></button>
        {close && <button aria-label="關閉交易回放" onClick={close}><X size={17}/></button>}
      </div>
    </div>
    {group && group.length > 1 && <div className="tl-fills" role="group" aria-label="選擇成交紀錄">
      {group[0].index !== group.at(-1)!.index && <small>相鄰交易日 · {group.length} 筆成交</small>}
      {group.map(({position: p, buy: entry, index: day}) => <button key={p.id + '-' + day} aria-pressed={item === p}
        onClick={() => onSelect(p, group)}>{data.curve[day].date.slice(2).replaceAll('-', '/')} <b className={entry ? 'tl-buy' : 'tl-sell'}>{entry ? '買' : '賣'}</b> {p.buy.stock_name}</button>)}
    </div>}
    <div aria-live="polite">
      <div className="tl-flex tl-stock">
        <strong>{buy.stock_name} <small>{buy.stock_code}</small></strong>
        <b>{pct(rate)}</b>
      </div>
      <div className="tl-flex tl-small">
        <span>{number(buy.quantity)} 股 · 持有 {item.sessions} 個交易日</span>
        <span>{sell ? '已實現' : '未實現'} {number(pnl, 2, true)} 元</span>
      </div>
    </div>
    {!saved && query.isPending ? <small>正在讀取本機日線…</small>
      : query.isError ? <small>目前無法讀取本機日線。<button onClick={() => void query.refetch()}>重試</button></small>
        : <Candles key={item.id} data={data} bars={bars} position={item} strategy={strategy}/>}
    {!saved && !!bars.length && <small>舊報告的 K 線與指標採目前本機行情，成交沿用原始紀錄。</small>}
    <div className="tl-leg">
      <div className="tl-flex"><b><span className="tl-buy">買進</span>&emsp;{buy.date} 開盤</b><b>{number(price(buy), 6)} 元</b></div>
      <p>{buy.signal_date} 收盤判斷，{strategyReason(buy.reason)}{signal && '當日排名第 ' + signal.rank + '。'}</p>
    </div>
    <div className={'tl-leg ' + (sell ? 'tl-sold' : 'tl-unsold')}>
      <div className="tl-flex"><b>{sell ? <><span className="tl-sell">賣出</span>&emsp;{sell.date} 開盤</>
        : <><span>仍持有</span>&emsp;{sample.end} 估值</>}</b><b>{number(item.price, 6)} 元</b></div>
      <p>{sell ? sell.signal_date + ' 收盤判斷，' + strategyReason(sell.reason)
        : (sample.days.at(-1)?.exits.includes(buy.stock_code) ? '期末已有賣出訊號，尚無下一交易日開盤可供模擬。' : '回測結束時尚未賣出。') + '按最後可用價格估算，未扣未來賣出費稅。'}</p>
    </div>
    {unchecked > 0 && <small className="tl-buy">有 {unchecked} 天缺少足夠日線，無法檢查賣出條件。</small>}
    <div className="tl-costs">
      <div className="tl-flex">買進支出（含手續費）<b>{number(item.cost)} 元</b></div>
      <div className="tl-flex">{sell ? '賣出淨額（已扣費稅）' : '期末持股市值'}<b>{number(item.value)} 元</b></div>
      <div className="tl-flex">{sell ? '這筆交易損益' : '期末帳面損益'}<strong>{number(pnl, 2, true)} 元</strong></div>
      <small>費稅 {number(fees)} 元、滑價 {number(slippage)} 元已計入。</small>
    </div>
  </section>
}
