import { useState } from 'react'
import { Link } from 'react-router-dom'
import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import type { ValidationJob, ValidationReport, ValidationSample } from '../../api/strategyValidation'
import { formatCurrency, formatPercent } from '../../shared/format'
import { strategyReason } from './strategyReasons'

function amount(value?: number | null) {
  return value == null ? '—' : value.toLocaleString('zh-TW', { maximumFractionDigits: 2 }) + ' 元'
}

function percent(value?: number | null) {
  return value == null ? '—' : formatPercent(value)
}

const comparisons: [string, (sample: ValidationSample) => string | number][] = [
  ['策略淨報酬', s => percent(s.performance?.metrics.total_return.value)],
  ['等額持有報酬', s => percent(s.benchmark.total_return)],
  ['相對基準差額', s => {
    const value = s.performance?.metrics.total_return.value
    return value == null || s.benchmark.total_return == null ? '—'
      : ((value - s.benchmark.total_return) * 100).toFixed(2) + ' 個百分點'
  }],
  ['最大回撤', s => percent(s.performance?.metrics.max_drawdown.value)],
  ['基準最大回撤', s => percent(s.benchmark.max_drawdown)],
  ['平倉筆數', s => s.performance?.closed_trade_count ?? '—'],
  ['勝率', s => percent(s.performance?.metrics.win_rate.value)],
  ['平均每筆淨損益', s => amount(s.average_pnl)],
  ['獲利因子', s => s.performance?.metrics.profit_factor.value?.toFixed(2) ?? '—'],
  ['夏普比率', s => s.performance?.metrics.sharpe_ratio.value?.toFixed(2) ?? '—'],
  ['交易費稅', s => amount(s.performance?.costs.total)],
  ['滑價影響', s => s.performance ? amount(s.slippage) : '—'],
  ['未成交筆數', s => s.skipped_orders.length],
  ['可計算日 / 交易日', s => s.ready_days + ' / ' + s.days.length],
]

function StudyChart({ sample }: { sample: ValidationSample }) {
  return <div className="sv-chart" aria-label="策略與等額持有淨值">
    <ResponsiveContainer width="100%" height="100%">
      <LineChart data={sample.curve} margin={{ left: 8, right: 12 }}>
        <CartesianGrid vertical={false} strokeDasharray="3 4" stroke="var(--line2,#d6e1da)" />
        <XAxis dataKey={(row: ValidationSample['curve'][number]) => row.phase === 'initial' ? '期初' : row.date}
          minTickGap={24} tick={{ fontSize: 11, fill: 'var(--dim,#4f6b66)' }} />
        <YAxis domain={['auto', 'auto']} width={84} tickFormatter={formatCurrency} tick={{ fontSize: 11, fill: 'var(--dim,#4f6b66)' }} />
        <Tooltip formatter={value => amount(Number(value))} contentStyle={{ background: 'var(--panel,#fff)', borderColor: 'var(--line2,#d6e1da)' }} />
        <Legend />
        <Line dataKey="equity" name="策略淨值" stroke="var(--accent,#0c7c59)" strokeWidth={2.5} dot={false} isAnimationActive={false} />
        {sample.benchmark.invested_count > 0 && <Line dataKey="benchmark" name="等額持有" stroke="var(--u,#ad762b)" strokeWidth={2}
          strokeDasharray="6 3" dot={false} isAnimationActive={false} />}
      </LineChart>
    </ResponsiveContainer>
  </div>
}

function Decisions({ sample }: { sample: ValidationSample }) {
  const [index, setIndex] = useState(() => Math.max(0, sample.days.findIndex(day => day.selected.length > 0)))
  const day = sample.days[index]
  const next = sample.days[index + 1]?.date
  const nextTrades = sample.trades.filter(t => t.date === next && t.side === 'BUY')
  const nextRejected = sample.skipped_orders.filter(t => t.date === next && t.side === 'BUY')
  function orderStatus(code: string) {
    const trade = nextTrades.find(t => t.stock_code === code)
    if (trade) return trade.quantity.toLocaleString('zh-TW') + ' 股'
    return nextRejected.find(t => t.stock_code === code)?.reason ?? '區間結束'
  }
  return <details>
    <summary>逐日選股紀錄</summary>
    <label>收盤判斷日
      <select value={index} onChange={event => setIndex(Number(event.target.value))}>
        {sample.days.map((d, i) => <option value={i} key={d.date}>
          {d.date} · 入選 {d.selected.length} · 退出 {d.exits.length} · 待確認持倉 {d.unchecked_holdings.length}
        </option>)}
      </select>
    </label>
    <p>有收盤價 {day.observed} 檔，連續日線足夠 {day.ready} 檔，通過流動性 {day.liquid} 檔，符合進場 {day.candidates} 檔。</p>
    <p>持倉 {day.holdings} 檔，退出訊號 {day.exits.join('、') || '無'}。{next ? '下個開盤為 ' + next + '。' : '本段最後一天，不會跨段成交。'}</p>
    {!!day.unchecked_holdings.length && <p role="alert">無法檢查退出的持倉有 {day.unchecked_holdings.join('、')}。</p>}
    {day.selected.length > 0 ? <div className="sv-scroll"><table aria-label="當日入選名次">
      <thead><tr><th>排名</th><th>代碼</th><th>分數</th><th>分項與門檻</th><th>次日開盤</th></tr></thead>
      <tbody>{day.selected.map(s => <tr key={s.code}>
        <td>{s.rank}</td><td>{s.code}</td><td>{s.score.toFixed(2)}</td>
        <td className="sv-copy">{s.components.map(c => <p key={c.label}>
          {c.label} · {Number(c.value.toPrecision(5))} {c.comparison} {Number(c.threshold.toPrecision(5))}（{c.points.toFixed(1)} 分）
        </p>)}</td>
        <td>{s.blocked === 'excluded' ? '個人排除' : s.blocked === 'holding' ? '已有持倉' : orderStatus(s.code)}</td>
      </tr>)}</tbody>
    </table></div> : <p>這天沒有入選的股票。</p>}
  </details>
}

function Transactions({ sample }: { sample: ValidationSample }) {
  const [page, setPage] = useState(0)
  const [rejected, setRejected] = useState(0)
  const size = 50
  function paging(current: number, change: (n: number) => void, count: number) {
    return count > size && <div className="sv-actions">
      <button className="ghost-button" disabled={!current} onClick={() => change(current - 1)}>上一頁</button>
      <span>{current + 1} / {Math.ceil(count / size)}</span>
      <button className="ghost-button" disabled={(current + 1) * size >= count} onClick={() => change(current + 1)}>下一頁</button>
    </div>
  }
  return <>
    <details>
      <summary>成交與退出原因</summary>
      {Object.entries(sample.exit_reasons).map(([reason, value]) => <p key={reason}>
        {strategyReason(reason)} 共 {value.count} 筆，淨損益 {amount(value.pnl)}。
      </p>)}
      {!sample.trades.length ? <p>無成交。</p> : <div className="sv-scroll">
        <table aria-label="策略驗證成交"><thead><tr>
          {['訊號日', '成交日', '代碼', '方向', '股數', '成交價', '費稅', '滑價', '平倉損益', '原因'].map(v => <th key={v}>{v}</th>)}
        </tr></thead><tbody>
          {sample.trades.slice(page * size, (page + 1) * size).map(t => <tr key={t.stock_code + t.date + t.side}>
            <td>{t.signal_date}</td><td>{t.date}</td><td>{t.stock_code} {t.stock_name}</td>
            <td>{t.side === 'BUY' ? '買入' : '賣出'}</td><td>{t.quantity}</td><td>{t.fill_price ?? t.price}</td>
            <td>{amount(t.fee + t.tax)}</td><td>{amount(t.slippage ?? 0)}</td><td>{amount(t.pnl)}</td>
            <td className="sv-copy">{strategyReason(t.reason)}</td>
          </tr>)}
        </tbody></table>
      </div>}
      {paging(page, setPage, sample.trades.length)}
      {sample.performance?.open_positions.map(p => <p key={p.stock_code}>
        期末持有 {p.stock_code} {p.stock_name} · {p.quantity} 股 · 未實現 {amount(p.unrealized_pnl)}
      </p>)}
    </details>
    <details>
      <summary>未成交明細</summary>
      {!sample.skipped_orders.length ? <p>無未成交委託。</p> : <div className="sv-scroll">
        <table aria-label="驗證未成交委託"><thead><tr><th>日期</th><th>代碼</th><th>方向</th><th>原因</th></tr></thead>
          <tbody>{sample.skipped_orders.slice(rejected * size, (rejected + 1) * size).map(o => <tr key={o.stock_code + o.date + o.side}>
            <td>{o.date}</td><td>{o.stock_code}</td><td>{o.side === 'BUY' ? '買入' : '賣出'}</td><td>{o.reason}</td>
          </tr>)}</tbody>
        </table>
      </div>}
      {paging(rejected, setRejected, sample.skipped_orders.length)}
    </details>
  </>
}

function Segment({ sample, job }: { sample: ValidationSample, job: ValidationJob }) {
  const n = job.request.universe.length
  const unchecked = sample.days.filter(day => day.unchecked_holdings.length).length
  return <section className="sv-study" aria-label={sample.label + '明細'}>
    <h3>{sample.label} · {sample.start} 至 {sample.end}</h3>
    <SampleSummary sample={sample} />
    {(sample.coverage_gaps.length > 0 || unchecked > 0) && <div className="sv-hint sv-caution">
      {n} 檔中有 {sample.coverage_gaps.length} 檔無法全期計算，包含 {sample.missing_codes} 檔全期無法計算。
      {unchecked > 0 && <strong>共 {unchecked} 天有持倉無法檢查退出，可能低估風險。</strong>}
      <details>
        <summary>檢查資料缺口與個股回測</summary>
        <p>括號顯示可計算日數。缺日、暖機不足或價量異常會減少天數。點選代碼可前往個股回測補資料。</p>
        <div className="sv-links">{sample.coverage_gaps.map(g => <Link key={g.code} to={'/research?' + new URLSearchParams({
          view: 'backtest', symbol: g.code, candidate_strategy: job.request.strategy_name,
        })}>{g.code}（{g.days} / {sample.days.length}）</Link>)}</div>
      </details>
    </div>}
    {sample.performance ? <>
      <StudyChart sample={sample} />
      <details>
        <summary>成本、基準與持倉損益</summary>
        <p>最早可計算日 {sample.first_ready ?? '無'}，可銜接下個開盤的訊號計算日共 {sample.signal_days} 天。</p>
        <p>已實現 {amount(sample.performance.realized_pnl)}，未實現 {amount(sample.performance.unrealized_pnl)}。
          策略手續費 {amount(sample.performance.costs.fees)}，交易稅 {amount(sample.performance.costs.taxes)}，滑價 {amount(sample.slippage)}。</p>
        <p>基準在期初將本金平均分給全部 {n} 檔，首日開盤買到 {sample.benchmark.invested_count} 檔，未成交預算保留現金。
          基準費稅 {amount(sample.benchmark.fees_and_tax)}，滑價 {amount(sample.benchmark.slippage)}。</p>
      </details>
    </> : <p role="alert">本段缺乏可接續開盤的有效資料，未計算績效。</p>}
    <Decisions sample={sample} />
    <Transactions sample={sample} />
  </section>
}

function SampleSummary({ sample }: { sample: ValidationSample }) {
  const p = sample.performance
  const base = sample.benchmark.total_return
  const result = p?.metrics.total_return.value
  const unchecked = sample.days.some(day => day.unchecked_holdings.length > 0)
  const reason = !p || result == null ? '沒有足夠的有效交易日'
    : !sample.trades.length ? (sample.skipped_orders.length ? '所有委託均未成交' : '沒有模擬成交')
      : !p.closed_trade_count ? '尚無完整進出紀錄，報酬包含未實現損益'
        : base == null ? '等額持有基準沒有成交' : unchecked ? '有持倉無法完整檢查退出' : ''
  return <>
    <div className="desk-metrics">
      <div><small>扣成本後報酬</small><strong>{percent(result)}</strong></div>
      <div><small>最大回撤</small><strong>{percent(p?.metrics.max_drawdown.value)}</strong></div>
      <div><small>已完成交易</small><strong>{p ? p.closed_trade_count + ' 筆' : '—'}</strong></div>
    </div>
    {p && <p>同期等額持有報酬 {percent(base)}。策略已計入交易費稅 {amount(p.costs.total)}、滑價 {amount(sample.slippage)}。</p>}
    {reason ? <div className="sv-hint sv-caution">{sample.label}證據不足 · {reason}，無法可靠判斷相對表現。</div>
      : <p>單一期間不足以判斷長期穩定性，交易筆數較少時，單筆盈虧會大幅影響報酬。</p>}
  </>
}

export function ValidationResults({ report, job }: { report: ValidationReport, job: ValidationJob }) {
  const [index, setIndex] = useState(1)
  const policy = report.execution_policy
  return <>
    <div className="sv-actions" role="group" aria-label="樣本內外比較">
      {report.samples.map((s, i) => <button key={s.label} aria-pressed={i === index}
        className={i === index ? 'secondary-button' : 'ghost-button'} onClick={() => setIndex(i)}>檢視{s.label}</button>)}
      <span>樣本內為前段行情，樣本外為保留驗證的後段行情。</span>
    </div>
    <Segment key={index} sample={report.samples[index]} job={job} />
    <details>
      <summary>樣本內外比較</summary>
      <div className="sv-scroll sv-compare"><table aria-label="樣本內外比較">
        <thead><tr><th>衡量項目</th><th>樣本內</th><th>樣本外</th></tr></thead>
        <tbody>{comparisons.map(([title, metric]) => <tr key={title}><th>{title}</th>
          {report.samples.map(s => <td key={s.label}>{metric(s)}</td>)}
        </tr>)}</tbody>
      </table></div>
      <p>淨報酬含期末持股估值，已反映費稅與滑價。勝率、獲利因子與平均損益只計已平倉交易。破折號代表無法計算。歷史結果不保證未來獲利。</p>
      <p>{report.universe.notice} 將同一段樣本外資料反覆用於調整規則，會削弱獨立驗證的意義。</p>
    </details>
    <details>
      <summary>篩選、排序與成交假設</summary>
      <p>行情讀取時間 {new Date(report.captured_at).toLocaleString('zh-TW')}。含判斷日須有連續 {report.minimum_history} 筆完整日線，
        近 {report.turnover_days} 日每日成交額至少 {amount(report.minimum_turnover)} 且有成交。持倉另行檢查退出。</p>
      <p>每天按進場分數排序取前 {report.shortlist_limit} 名，同分按代碼排序。已有持倉與套用的個人排除名單不再買入，空缺不遞補。次日先賣再按名次配置，持倉已滿或現金不足會拒單。</p>
      <p>{report.ranking.formula} {report.ranking.notice}</p>
      <p>單邊手續費 {Number((policy.fee_rate * 100).toFixed(6))}%，最低 {amount(policy.minimum_fee)}。賣出交易稅 {percent(policy.tax_rate)}。{policy.comparison_note}</p>
      {policy.limitations.map(note => <p key={note}>{note}</p>)}
      <p>夏普比率用每日淨值報酬平均除以母體標準差，再乘以 √252，無風險利率設為 0。小樣本可能造成極端值。</p>
      <p className="sv-hint">股票母體 · {job.request.universe.join('、')}</p>
    </details>
  </>
}
