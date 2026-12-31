import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { isApiError, request } from '../../api/client'
import { useSession } from '../../shared/session/session'
import { formatPercent } from '../../shared/format'
import { strategyReason } from '../strategies/strategyReasons'
import { taipeiDateInput } from '../backtests/backtestPlanning'
import { Panel } from '../../shared/ui/Panel'
import { QueryStatus } from '../../shared/ui/QueryStatus'

type State = 'follow' | 'skip' | 'watch' | 'pending' | 'holding' | 'exit_pending' | 'closed' | 'blocked'
const status: Record<State, string> = {
  follow: '計畫進場', skip: '放棄', watch: '觀察', pending: '等待次日開盤', holding: '持有中',
  exit_pending: '已觸發退出，等待次日開盤', closed: '已出場', blocked: '資料待確認',
}
type Outcome = {
  state: State; reason: string | null; entry_price: number | null; entry_day: string | null
  exit_price: number | null; exit_day: string | null; gross_return: number | null; mark: number | null; through: string | null
}
type Decision = {
  id: number; code: string; batch_id: string; stock_name: string; choice: 'follow' | 'skip' | 'watch'
  signal_day: string; strategy_title: string; strategy_name: string; strategy_version: string
  rationale: string; reason: string; rules: string[]; recorded_later: boolean; created_at: string
  system: Outcome; personal: Outcome; fills: { side: string; note: string; trade_date: string }[]
}

function journalError(error: Error) {
  return isApiError(error) && typeof error.detail === 'string' && [409, 422, 503].includes(error.status)
    ? error.detail : error.message
}

export function RecordDecision({ code, batch }: { code: string; batch: string }) {
  const queryClient = useQueryClient()
  const create = useMutation({
    mutationFn: (form: FormData) => request<Decision>('/trade-journal', {
      method: 'POST', body: JSON.stringify({ batch_id: batch, code, choice: form.get('choice'), rationale: form.get('rationale') }),
    }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['trade-journal'] }),
  })
  return <details className="record-decision">
    <summary>記錄交易決策</summary>
    <p>保存這次訊號與你的選擇，日後對照原策略的進出場。只記錄，不下單。</p>
    {create.data ? <p role="status">已記錄「{status[create.data.choice]}」。 <Link to="/investments?view=journal">查看交易日誌</Link></p>
      : <form onSubmit={event => { event.preventDefault(); create.mutate(new FormData(event.currentTarget)) }}>
        <label>我的決定<select name="choice"><option value="watch">觀察</option><option value="follow">計畫進場</option><option value="skip">放棄</option></select></label>
        <label>判斷理由<input name="rationale" maxLength={600} required pattern=".*\S.*" placeholder="例如同產業的持倉已達上限" /></label>
        <button type="submit" className="primary-button" disabled={create.isPending}>儲存決策</button>
      </form>}
    {create.error && <p role="alert">{journalError(create.error)} <Link to="/investments?view=journal">查看交易日誌</Link></p>}
  </details>
}

function FillForm({ item }: { item: Decision }) {
  const queryClient = useQueryClient()
  const entry = item.fills.length === 0
  const record = useMutation({
    mutationFn: (form: FormData) => request<Decision>(`/trade-journal/${item.id}/fills`, {
      method: 'POST', body: JSON.stringify({ side: entry ? 'BUY' : 'SELL', trade_date: form.get('day'),
        price: Number(form.get('price')), note: form.get('note') }),
    }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['trade-journal'] }),
  })
  return <details className="record-decision">
    <summary>登記我的{entry ? '進場' : '出場'}</summary>
    <p>請填寫訊號日之後的實際成交日與價格。每筆決策記錄一次進場與一次出場，儲存後無法覆寫。</p>
    <form onSubmit={event => { event.preventDefault(); record.mutate(new FormData(event.currentTarget)) }}>
      <label>成交日<input name="day" type="date" required min={item.personal.entry_day ?? item.signal_day} max={taipeiDateInput()} /></label>
      <label>每股成交價<input name="price" type="number" required min="0.0001" step="any" /></label>
      <label>備註<input name="note" maxLength={600} /></label>
      <button type="submit" className="secondary-button" disabled={record.isPending}>儲存成交</button>
    </form>
    {record.error && <p role="alert">{journalError(record.error)}</p>}
  </details>
}

function OutcomeCard({ title, value }: { title: string; value: Outcome }) {
  return <section className="desk-outcome">
    <span>{title}</span><strong>{status[value.state]}</strong>
    {value.entry_day && <p>{value.entry_day} 進場 {value.entry_price} 元</p>}
    {value.exit_day && <p>{value.exit_day} 出場 {value.exit_price} 元</p>}
    {value.mark !== null && <p>{value.through} 收盤 {value.mark} 元</p>}
    {value.gross_return !== null && <p>價差報酬 {formatPercent(value.gross_return)}</p>}
    {value.reason && <p>{strategyReason(value.reason)}</p>}
  </section>
}

export function TradeJournal() {
  const { user, localPersonalMode } = useSession()
  const [pages, setPages] = useState<number[]>([])
  const before = pages.at(-1)
  const query = useQuery({ queryKey: ['trade-journal', user?.id, before],
    queryFn: () => request<Decision[]>('/trade-journal', { params: { before, limit: 21 } }), retry: false })
  const rows = query.data?.slice(0, 20) ?? []
  const pairs = rows.filter(row => row.system.gross_return !== null && row.personal.gross_return !== null && !row.recorded_later)
  const skipped = rows.filter(row => row.choice === 'skip' && row.system.gross_return !== null && !row.recorded_later)
  return <Panel title="交易日誌" subtitle="原策略與個人決策" action={
    <button className="secondary-button" onClick={() => query.refetch()} disabled={query.isFetching}>更新追蹤</button>}>
    <p>依原精選策略重算後續已確認日線，收盤判斷、次一交易日開盤模擬。個人紀錄由你填寫，與帳戶及模擬委託分開。</p>
    {(query.error || query.isPending) && <QueryStatus query={query} label="交易日誌" />}
    {query.data && !rows.length && <div className="empty-card">{localPersonalMode
      ? <>尚無可回看的模擬決策。今日機會的追蹤與略過會保存在 <Link to="/research?view=watchlist">關注與決策</Link>。</>
      : <>在 <Link to="/research">精選股票</Link> 記下觀察、進場或放棄的理由，就能在這裡回看結果。</>}</div>}
    {rows.length > 0 && <>
      <div className="desk-metrics">
        <div><span>可成對比較</span><strong>{pairs.length} 筆</strong><small>雙方皆已出場</small></div>
        <div><span>個人平均報酬差</span><strong>{pairs.length
          ? `${(100 * pairs.reduce((sum, row) => sum + row.personal.gross_return! - row.system.gross_return!, 0) / pairs.length).toFixed(2)} 個百分點` : '—'}</strong>
          <small>個人減原策略</small></div>
        <div><span>放棄後原策略平均報酬</span><strong>{skipped.length ? formatPercent(skipped.reduce((sum, row) => sum + row.system.gross_return!, 0) / skipped.length) : '—'}</strong>
          <small>原策略已出場 {skipped.length} 筆</small></div>
      </div>
      <p>僅統計本頁訊號當日記錄的決策。依原始價計算單筆價差，未計費稅、滑價、配息或資金限制。結果會隨後續行情修訂更新。</p>
    </>}
    {rows.map(item => <article key={item.id} className="desk-decision">
      <header><Link to={`/research?view=chart&symbol=${item.code}&candidate_strategy=${item.strategy_name}`}>{item.code} {item.stock_name}</Link>
        <span>{item.signal_day} · {item.strategy_title} v{item.strategy_version}</span></header>
      <p>{strategyReason(item.reason)}</p>
      <p><strong>決定當下 · {status[item.choice]}</strong> <span>{item.rationale}</span></p>
      {item.recorded_later && <p className="desk-warning">事後記錄，未納入當日決策統計。</p>}
      <div className="desk-pair"><OutcomeCard title="原策略" value={item.system} /><OutcomeCard title="我的操作" value={item.personal} /></div>
      {item.fills.map(fill => fill.note && <p key={fill.side}>{fill.trade_date} · {fill.note}</p>)}
      {item.choice !== 'skip' && item.fills.length < 2 && <FillForm key={item.fills.length} item={item} />}
      <details><summary>當時的持有與出場條件</summary>{item.rules.map(rule => <p key={rule}>{rule}</p>)}
        <Link to={`/research?candidate_batch=${item.batch_id}&candidate_strategy=${item.strategy_name}`}>查看原精選批次</Link></details>
    </article>)}
    <div className="inline-actions">
      {pages.length > 0 && <button onClick={() => setPages(pages.slice(0, -1))}>較新紀錄</button>}
      {query.data && query.data.length > 20 && <button onClick={() => setPages([...pages, rows[19].id])}>較早紀錄</button>}
    </div>
  </Panel>
}
