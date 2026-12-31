import { useQuery } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { isApiError, request } from '../../api/client'
import type { CashSource } from '../../api/contracts'
import { validationApi } from '../../api/strategyValidation'
import { formatPercent } from '../../shared/format'
import { useSession } from '../../shared/session/session'
import { CapitalInput } from '../backtests/CapitalInput'
import { useCapital } from '../backtests/capital'
import { researchStrategy } from '../strategies/researchStrategy'
import { OpportunityContext } from '../strategies/OpportunityContext'
import { price, type TechnicalReview } from './technicals'
import { KLineChart } from './KLineChart'
import { USEquityChart } from './USEquityChart'
import './technical-review.css'
import './us-research.css'

type Quote = Pick<TechnicalReview, 'code' | 'title' | 'strategy' | 'bars'> & {
  source: 'csv' | 'yahoo'
  entry: NonNullable<TechnicalReview['entry']>
  minimum_history: number
}
export type Study = Quote & {
  execution_policy: { calendar: 'NYSE' | 'weekday_fallback' }
  holding: TechnicalReview['holding']
  capital: number
  cash_source?: CashSource
  fee_bps: number
  slippage_bps: number
  performance: {
    equity: number; fees: number; unfilled: number; total_return: number; max_drawdown: number
    benchmark_return: number; start_date: string; pending: 'BUY' | 'SELL' | null
    curve: Array<{ date: string; equity: number }>
    trades: Array<{
      signal_date: string; date: string; quantity: number; price: number
      side: 'BUY' | 'SELL'; fee: number; reason: string
    }>
  }
}

function Simulation({ study }: { study: Study }) {
  const { performance: result, holding, capital, cash_source: source } = study
  const closed = result.trades.filter(row => row.side === 'SELL').length
  return <section className="us-study__result" aria-label="美股單股回測">
    <header className="technical-review__header">
      <h3>{study.code} · {study.title}</h3>
      <small>{result.start_date} 至 {study.bars.at(-1)?.trade_date} · {study.source === 'csv' ? 'CSV' : 'Yahoo Finance'}</small>
    </header>
    <div className="desk-metrics">
      <div><small>扣成本後報酬</small><strong>{formatPercent(result.total_return)}</strong></div>
      <div><small>最大回撤</small><strong>{formatPercent(result.max_drawdown)}</strong></div>
      <div><small>已完成交易</small><strong>{closed} 筆</strong></div>
    </div>
    <USEquityChart study={study} />
    <p>{source ? (source.scope === 'both' ? 'CCC 與 YA' : source.scope) : '手動設定'} · 本金 USD {price(capital)}，
      期末 USD {price(result.equity)}。手續費 USD {price(result.fees)}，單邊滑價 {study.slippage_bps} 基點。</p>
    {holding && <p>期末仍持有 {holding.quantity} 股，以最後收盤價估值。</p>}
    {!result.trades.length ? <p className="technical-note">這段期間沒有模擬成交，無法評估買賣成果。</p>
      : !closed && <p className="technical-note">尚無完整進出交易，報酬包含未實現損益。</p>}
    {result.pending && <p>最後一日出現{result.pending === 'BUY' ? '買入' : '賣出'}訊號，尚無下一筆開盤價，未計成交。</p>}
    {result.unfilled > 0 && <p>有 {result.unfilled} 次資金不足以買入一股，未成交。</p>}
    <details>
      <summary>交易明細與成本 · {result.trades.length} 筆成交</summary>
      <p>單邊手續費 {study.fee_bps} 基點。按次一交易日開盤價計入滑價，期末持股不強制賣出。回撤按每日收盤權益計算。</p>
      <p>同期直接持有 {study.code}，按相同本金、整股與交易成本試算，報酬為 {formatPercent(result.benchmark_return)}。</p>
      {source && <p>現金快照匯入於 {new Date(source.imported_at).toLocaleString('zh-TW')}{source.stale && '，驗證時已超過 48 小時'}。</p>}
      {result.trades.length > 0 && <><small className="us-study__scroll-hint">左右捲動可看全部成交欄位。</small>
        <div className="us-study__scroll" tabIndex={0} role="region" aria-label="成交明細，可橫向捲動">
        <table aria-label="模擬成交紀錄">
          <thead><tr><th>訊號日</th><th>成交日</th><th>方向</th><th>股數</th><th>成交價</th><th>手續費</th><th>成交依據</th></tr></thead>
          <tbody>{result.trades.map(trade => <tr key={trade.date}>
            <td>{trade.signal_date}</td><td>{trade.date}</td><td>{trade.side === 'BUY' ? '買入' : '賣出'}</td>
            <td>{trade.quantity}</td><td>{price(trade.price)}</td><td>{price(trade.fee)}</td><td>{trade.reason}</td>
          </tr>)}</tbody>
        </table>
      </div></>}
    </details>
  </section>
}

function ResearchResult({ data }: { data: Quote | Study }) {
  const { entry, bars } = data
  const last = bars.at(-1)!
  const holding = 'performance' in data ? data.holding : null
  const current = holding ?? entry
  return <>
    {'performance' in data && <Simulation study={data} />}
    <header className="technical-review__header">
      <div><small>{data.source === 'csv' ? '匯入 CSV' : 'Yahoo Finance'} · {bars[0].trade_date} 至 {last.trade_date} · {bars.length} 筆</small>
        <h3>{data.code} · USD {price(last.close_price)}</h3></div>
      <strong>{data.title}</strong>
    </header>
    <div className={'technical-review__summary signal-' + current.signal}>
      <strong>{holding ? (holding.signal === 'SELL' ? '回測部位出現退出訊號' : '回測部位續持')
        : entry.signal === 'BUY' ? '符合進場條件' : '等待進場'}</strong>
      <span>{current.reason}</span>
    </div>
    <KLineChart review={data} />
    <div className="us-study__rules">
      <div><h4>進場條件</h4>
        {entry.conditions.map(item => <p key={item.key}>{item.label} · {item.passed ? '符合' : '未符合'}<br />
          實際 USD {price(Number(item.value))} · 門檻 USD {price(Number(item.threshold))}</p>)}
      </div>
      <div><h4>退出條件</h4><p>{entry.exit_rule}</p>
        {holding && <p>{holding.entry_date} 模擬買入 {holding.quantity} 股，每股 USD {price(holding.entry_price)}。</p>}
      </div>
    </div>
    <small>採紐約今日之前的日線，未調整拆股。條件以原始精度判斷。
      {'performance' in data ? data.execution_policy.calendar === 'NYSE'
        ? '已核對暖機與回測期間的美股交易日。' : '部分年份沒有休市日曆，僅核對平日連續。'
        : '判讀使用來源日線，未核對休市日。'}</small>
  </>
}

function StudyForm({ initialSymbol, budget }: { initialSymbol: string, budget?: ReturnType<typeof useCapital> }) {
  const { localPersonalMode } = useSession()
  const [params, setParams] = useSearchParams()
  const [draft, setDraft] = useState(params)
  const [editingSymbol, setEditingSymbol] = useState<string | null>(null)
  const fields = localPersonalMode ? params : draft
  // Keep fast keystrokes synchronous while the router updates the header's target.
  const symbol = editingSymbol ?? fields.get('symbol') ?? initialSymbol
  const source = fields.get('source') === 'csv' ? 'csv' : 'yahoo'
  const name = researchStrategy(fields)
  const endDate = fields.get('end_date') ?? ''
  function change(field: 'symbol' | 'source' | 'candidate_strategy' | 'end_date', value: string) {
    // BrowserRouter replaces the URL before its transition finishes rendering.
    // Keep fast edits to other fields from restoring an earlier, partial ticker.
    const updated = new URLSearchParams(localPersonalMode ? window.location.search : fields)
    updated.set(field, value)
    if (field === 'symbol') {
      setEditingSymbol(value)
      updated.delete('origin')
    }
    if (localPersonalMode) setParams(updated, { replace: true })
    else setDraft(updated)
  }
  type Analysis = { name: string; busy?: boolean; result?: Quote | Study; error?: string }
  // Preserve the inputs on rule changes, but never reuse a result or a late reply.
  const [analysis, setAnalysis] = useState<Analysis>({ name })
  if (analysis.name !== name) setAnalysis({ name })
  const { busy = false, result, error } = analysis
  const options = useQuery({ queryKey: ['strategy-validation', 'options'], queryFn: validationApi.options })
  const strategy = options.data?.find(item => item.name === name)
  const next = new URLSearchParams({ view: 'us-backtest', symbol: symbol.trim().toUpperCase(), candidate_strategy: name, source })
  if (endDate) next.set('end_date', endDate)
  if (params.has('owner')) next.set('owner', params.get('owner')!)
  if (params.has('origin')) next.set('origin', params.get('origin')!)
  function reset() {
    setAnalysis({ name })
  }

  async function run(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy || !strategy || (budget && !budget.ready)) return
    const form = new FormData(event.currentTarget)
    const pending = { name, busy: true }
    setAnalysis(pending)
    function finish(outcome: Pick<Analysis, 'error' | 'result'>) {
      setAnalysis(current => current === pending ? { name, ...outcome } : current)
    }
    try {
      let csvText = ''
      if (source === 'csv') {
        const file = form.get('csv')
        if (!(file instanceof File) || !file.size || file.size > 1_000_000) {
          finish({ error: '請選擇非空白、1 MB 以內的 UTF-8 CSV 檔。' })
          return
        }
        csvText = await file.text()
      }
      const payload = { source, csv_text: csvText, symbol: symbol.trim().toUpperCase(), strategy: name, end_date: endDate || null }
      const data = await request<Quote | Study>(budget ? '/us-research/analyze' : '/us-research/quote', {
        method: 'POST',
        body: JSON.stringify(budget ? {
          ...payload, ...budget.payload, start_date: form.get('start') || null,
          fee_bps: Number(form.get('fee')), slippage_bps: Number(form.get('slippage')),
        } : payload),
      })
      finish({ result: data })
    } catch (err) {
      await budget?.refreshOnConflict(err)
      finish({ error: isApiError(err) ? (typeof err.detail === 'string' ? err.detail : err.message)
        : '無法完成分析，請確認檔案與連線。' })
    }
  }

  const end = <label>{budget ? '回測截止日' : '判讀截止日'}<input name="end" type="date" value={endDate}
    onChange={event => change('end_date', event.target.value)} /></label>
  return <section className="technical-review us-study" aria-label={budget ? '美股個股回測' : '美股個股研究'}>
    <header className="us-study__title">
      <h3>{budget ? '美股個股回測' : '美股研究'}</h3>
      <small>美元 USD · 紐約日期</small>
    </header>
    {budget && <OpportunityContext symbol={symbol} />}
    <form onSubmit={run} onChange={reset}>
      <fieldset disabled={busy} className={budget ? 'us-study__plan' : undefined}>
        <div className="us-study__inputs">
          <div className="us-study__fields">
            <label>美股代碼<input name="symbol" maxLength={16} value={symbol} onBlur={() => setEditingSymbol(null)}
              onChange={event => change('symbol', event.target.value.toUpperCase())}
              placeholder="例如 AAPL" required /></label>
            <label>行情來源<select value={source} onChange={event => change('source', event.target.value)}>
              <option value="yahoo">Yahoo Finance · 近兩年</option><option value="csv">匯入 CSV</option>
            </select></label>
            {(!budget || !localPersonalMode) && <label>研究策略<select name="strategy" value={name} onChange={event => change('candidate_strategy', event.target.value)}>
              {!strategy && <option disabled value={name}>{options.isPending ? '讀取中…' : '請選擇策略'}</option>}
              {options.data?.map(item => <option key={item.name} value={item.name}>{item.title}</option>)}
            </select></label>}
            {!budget && end}
          </div>
          {source === 'csv' ? <>
            <label>日線 CSV 檔案<input type="file" name="csv" accept=".csv,text/csv" required /></label>
            <small>UTF-8，1 MB 以內，最多 1,500 筆。欄名 Date,Open,High,Low,Close,Volume，可加 Symbol,Currency。僅用於本次計算，不保存檔案。</small>
            {budget && <small>比較線另查 Yahoo Finance 的 ETF 日線，查詢時不會將 CSV 內容傳給 Yahoo。</small>}
          </> : <small>送出後才向 Yahoo 查詢代碼。若來源暫停，可改用 CSV。</small>}
          {strategy && <small>{(!budget || !localPersonalMode) && strategy.description} {budget ? '起始日前' : '含判讀日'}需有 {strategy.minimum_history} 筆完整日線。</small>}
        </div>
        {budget && <CapitalInput budget={budget} />}
        {budget && <details>
          <summary>調整期間與成本</summary>
          <div className="us-study__fields">
            <label>回測起始日<input name="start" type="date" /></label>{end}
            <label>單邊手續費（基點）<input name="fee" type="number" min="0" max="1000" step="any" defaultValue="0" required /></label>
            <label>單邊滑價（基點）<input name="slippage" type="number" min="0" max="1000" step="any" defaultValue="5" required /></label>
          </div>
          <small>日期留白使用全部可回測期間。收盤判斷，次一開盤成交。
            1 基點為 0.01%。不計稅、最低費用、匯差、股息與流動性限制。</small>
        </details>}
        {(options.error || (!options.isPending && !strategy)) && <p role="alert">無法取得這套策略，請重新選擇或稍後再試。 <button type="button"
          disabled={options.isFetching} onClick={() => void options.refetch()}>重新讀取策略</button></p>}
        <div className="us-study__actions">
          <button className="primary-button" type="submit" aria-busy={busy} disabled={!strategy || !symbol.trim() || (budget && !budget.ready)}>
            {busy ? '讀取中…' : budget ? '開始驗證' : '查看日線與判讀'}
          </button>
          {budget ? <small>每次用可用美元買入整數股，僅供模擬，不會下單。</small>
            : !!symbol.trim() && <Link to={'/research?' + next}>前往策略驗證 →</Link>}
        </div>
      </fieldset>
    </form>
    {error && <p className="technical-note" role="alert">{error}</p>}
    {result && result.code === symbol.trim().toUpperCase().replace('.', '-') && result.strategy === name && result.source === source &&
      (!('performance' in result) || result.cash_source?.scope === budget?.payload.cash_scope) &&
      <ResearchResult data={result} />}
  </section>
}

function USBacktest({ symbol }: { symbol: string }) {
  const budget = useCapital('USD')
  return <StudyForm initialSymbol={symbol} budget={budget} />
}

export function USResearch({ lab = false }: { lab?: boolean }) {
  const [params] = useSearchParams()
  const symbol = params.get('symbol')?.trim().toUpperCase() ?? 'AAPL'
  return lab ? <USBacktest symbol={symbol} /> : <StudyForm initialSymbol={symbol} />
}
