import { useState, type FormEvent } from 'react'
import { Check, Minus } from 'lucide-react'
import { useSearchParams } from 'react-router-dom'
import { isApiError, request } from '../api/client'
import { price, type TechnicalReview } from '../lib/technicals'
import { KLineChart } from './KLineChart'
import './technical-review.css'
import './us-research.css'

type Trade = {
  signal_date: string; date: string; quantity: number; price: number
  side: 'BUY' | 'SELL'; fee: number; reason: string
}
type Study = TechnicalReview & {
  source: 'csv' | 'yahoo'
  entry: NonNullable<TechnicalReview['entry']>
  currency: 'USD'
  capital: number
  fee_bps: number
  slippage_bps: number
  performance: {
    equity: number; fees: number; unfilled: number; total_return: number; max_drawdown: number
    benchmark_return: number; trades: Trade[]; start_date: string; pending: 'BUY' | 'SELL' | null
  }
}

const percent = (value: number) => `${(value * 100).toFixed(2)}%`
function reading(value: number | boolean, unit: string) {
  if (typeof value === 'boolean') return value ? '是' : '否'
  if (unit === '比例') return percent(value)
  if (unit === 'USD') return `$${price(value)}`
  return value.toLocaleString('zh-TW', { maximumFractionDigits: 4 }) + unit
}

function Simulation({ study }: { study: Study }) {
  const { performance: result, holding, capital } = study
  return <section className="technical-risk" aria-label="美股單股回測">
    <header><h4>單股回測 · USD</h4><span>{result.start_date} 至 {study.bars.at(-1)?.trade_date}</span></header>
    <div className="technical-risk__result">
      <div>策略報酬<strong>{percent(result.total_return)}</strong></div>
      <div>買入持有<strong>{percent(result.benchmark_return)}</strong></div>
      <div><span>最大回撤</span><strong>{percent(result.max_drawdown)}</strong></div>
      <div>期末權益<strong>${price(result.equity)}</strong></div>
    </div>
    <p>起始 ${price(capital)} · 共成交 {result.trades.length} 筆 · 累計手續費 ${price(result.fees)} ·
      {holding ? ` 期末持有 ${holding.quantity} 股，按最後一日收盤估值` : ' 期末空手'}。</p>
    {result.pending && <p className="technical-note">最後一日出現{result.pending === 'BUY' ? '買入' : '賣出'}訊號，尚無下一筆開盤價，未計成交。</p>}
    {result.unfilled > 0 && <p className="technical-note">有 {result.unfilled} 次資金不足以買入一股，未成交。</p>}
    <small>起點前至少用 65 筆日線建立指標，以前一筆收盤判斷首日開盤是否進場。買入持有在同一起點買進，與策略採相同成本，期末均不強制平倉。回撤按每日收盤權益計算。</small>
    {result.trades.length > 0 ? <div className="us-study__scroll">
      <table aria-label="模擬成交紀錄">
        <thead><tr><th>訊號日</th><th>成交日</th><th>方向</th><th>股數</th><th>成交價</th><th>手續費</th><th>成交依據</th></tr></thead>
        <tbody>{result.trades.map(trade => <tr key={trade.date}>
          <td>{trade.signal_date}</td><td>{trade.date}</td><td>{trade.side === 'BUY' ? '買入' : '賣出'}</td>
          <td>{trade.quantity}</td><td>{price(trade.price)}</td><td>{price(trade.fee)}</td><td>{trade.reason}</td>
        </tr>)}</tbody>
      </table>
    </div> : <p>這段期間沒有模擬成交。</p>}
  </section>
}

function ResearchResult({ study }: { study: Study }) {
  const { entry, holding, bars } = study
  const last = bars.at(-1)!
  const current = holding ?? entry
  return <>
    <header className="technical-review__header">
      <div><span>{study.source === 'csv' ? '自行匯入 CSV' : 'Yahoo Finance'} · {bars[0].trade_date} 至 {last.trade_date} · {bars.length} 筆</span>
        <h3>{study.code} <small>{study.currency}</small> {price(last.close_price)}</h3></div>
      <div><strong>{study.title}</strong><small>單股歷史研究 · 版本 {study.version}</small></div>
    </header>
    <div className={`technical-review__summary signal-${current.signal}`}>
      <strong>{holding ? (holding.signal === 'SELL' ? '回測部位出現退出訊號' : '回測部位續持')
        : entry.signal === 'BUY' ? '符合進場條件' : '等待進場'}</strong>
      <span>{current.reason}</span>
    </div>
    <KLineChart review={study} />
    <div className="technical-review__details">
      <div className="technical-evidence">
        <h4>{last.trade_date} 進場條件 <span>{entry.conditions.filter(item => item.passed).length} / {entry.conditions.length}</span></h4>
        <ul>{entry.conditions.map(item => <li key={item.key} className={item.passed ? 'met' : 'waiting'}>
          <span role="img" aria-label={item.passed ? '符合' : '未符合'}>{item.passed ? <Check size={15} /> : <Minus size={15} />}</span>
          <span>{item.label}</span>
          <strong>{reading(item.value, item.unit)} · 須 {item.comparison} {reading(item.threshold, item.unit)}</strong>
        </li>)}</ul>
        <small>判斷採原始精度，畫面數字經過四捨五入。回測持有時不加碼。</small>
      </div>
      <div className="technical-review__thesis">
        <h4>{holding ? '回測持倉' : '假設進場後'} · USD</h4>
        {holding && <p>{holding.entry_date} 以 ${price(holding.entry_price)} 買入 {holding.quantity} 股。</p>}
        <div className="technical-review__metrics">
          <span>{current.structure_label} {price(current.structure_level)}</span>
          <span>{holding ? '持倉' : '試算'}保護價 {price(current.protective_stop)}</span>
        </div>
        <h5>持有理由</h5><p>{entry.hold_reason}</p>
        <h5>退出條件</h5><p>{entry.exit_rule}</p>
        <small>持倉來自回測，與實際帳戶無關。跳空可能使成交價低於保護價。</small>
      </div>
    </div>
    <Simulation study={study} />
  </>
}

function StudyForm({ initialSymbol }: { initialSymbol: string }) {
  const [source, setSource] = useState('yahoo')
  const [result, setResult] = useState<Study | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  function reset() {
    setError('')
    setResult(null)
  }

  async function run(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy) return
    const form = new FormData(event.currentTarget)
    reset()
    setBusy(true)
    try {
      let csvText = ''
      if (source === 'csv') {
        const file = form.get('csv')
        if (!(file instanceof File) || !file.size || file.size > 1_000_000) {
          setError('請選擇非空白、1 MB 以內的 UTF-8 CSV 檔。')
          return
        }
        csvText = await file.text()
      }
      const data = await request<Study>('/us-research/analyze', {
        method: 'POST',
        body: JSON.stringify({
          source, csv_text: csvText, symbol: String(form.get('symbol')).trim().toUpperCase(),
          strategy: form.get('strategy'), capital: Number(form.get('capital')),
          start_date: form.get('start') || null, end_date: form.get('end') || null,
          fee_bps: Number(form.get('fee')), slippage_bps: Number(form.get('slippage')),
        }),
      })
      setResult(data)
    } catch (err) {
      setError(isApiError(err)
        ? (err.status === 502 && typeof err.detail === 'string' ? err.detail : err.message)
        : '無法完成分析，請確認檔案與連線。')
    } finally {
      setBusy(false)
    }
  }

  return <section className="technical-review us-study" aria-label="美股個股研究">
    <header className="technical-review__header">
      <div><span>美國市場 · 美元 USD · 紐約日期</span><h3>美股個股研究</h3></div>
      <small>研究中 · 不會下單或同步持股</small>
    </header>
    <form onSubmit={run} onChange={reset}>
      <fieldset disabled={busy}>
        <label>美股代碼<input name="symbol" maxLength={16} defaultValue={initialSymbol} placeholder="例如 AAPL" required /></label>
        <label>行情來源<select value={source} onChange={event => setSource(event.target.value)}>
          <option value="yahoo">Yahoo Finance · 近兩年</option><option value="csv">匯入 CSV</option>
        </select></label>
        <label>研究策略<select name="strategy">
          <option value="trend">趨勢動能</option><option value="breakout">型態突破</option><option value="pullback">趨勢回檔</option>
        </select></label>
        <label>起始資金（USD）<input name="capital" type="number" min="1" max="1000000000" step="0.01" defaultValue="10000" required /></label>
        <label>單邊手續費（基點）<input name="fee" type="number" min="0" max="1000" step="any" defaultValue="0" required /></label>
        <label>單邊滑價（基點）<input name="slippage" type="number" min="0" max="1000" step="any" defaultValue="5" required /></label>
        <label>回測起始日<input name="start" type="date" /></label>
        <label>回測截止日<input name="end" type="date" /></label>
        <small>留白使用全部可回測期間。起點前需有 65 筆日線暖身，圖表會保留暖身資料，只顯示至截止日。</small>
        {source === 'csv' && <label className="us-study__wide">日線 CSV 檔案<input type="file" name="csv" accept=".csv,text/csv" required /></label>}
        <div className="us-study__wide us-study__actions">
          <small>{source === 'csv' ? 'UTF-8，最多 1 MB，66 至 1,500 筆。欄名 Date,Open,High,Low,Close,Volume，可加 Symbol,Currency。日期 YYYY-MM-DD，無代碼或幣別欄時請自行確認。只傳送日線檔至本服務計算，不保存。'
            : '按下分析後，伺服器才會向 Yahoo 查詢此代碼。公開來源可能延遲或暫停，亦可自行匯入 CSV。'}</small>
          <button type="submit">{busy ? '分析中…' : '分析與回測'}</button>
        </div>
      </fieldset>
    </form>
    <small>假設每次以全部可用現金買整股，收盤判斷、下一筆日線開盤成交，買高賣低計入滑價。1 基點為 0.01%。不計稅、最低費用、匯差、股息與流動性限制。
      僅用紐約今日之前的日線，依原始欄位計算，不另調整拆股或補齊缺日，未比對休市日。單股歷史績效無法預測未來。</small>
    {error && <p className="technical-note" role="alert">{error}</p>}
    {result && <ResearchResult study={result} />}
  </section>
}

export function USResearch() {
  const [params] = useSearchParams()
  const symbol = params.get('symbol')?.trim().toUpperCase() || 'AAPL'
  return <StudyForm key={symbol} initialSymbol={symbol} />
}
