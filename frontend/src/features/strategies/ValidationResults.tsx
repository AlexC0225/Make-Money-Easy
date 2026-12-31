import { useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { ValidationTimeline } from './timeline/ValidationTimeline'
import type { ValidationJob, ValidationReport, ValidationSample } from '../../api/strategyValidation'
import { formatPercent } from '../../shared/format'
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
  ['相較等額持有', s => {
    const value = s.performance?.metrics.total_return.value
    return value == null || s.benchmark.total_return == null ? '—'
      : ((value - s.benchmark.total_return) * 100).toFixed(2) + ' 個百分點'
  }],
  ['最大回撤', s => percent(s.performance?.metrics.max_drawdown.value)],
  ['等額持有最大回撤', s => percent(s.benchmark.max_drawdown)],
  ['平倉筆數', s => s.performance?.closed_trade_count ?? '—'],
  ['勝率', s => percent(s.performance?.metrics.win_rate.value)],
  ['平均每筆淨損益', s => amount(s.average_pnl)],
  ['獲利因子', s => s.performance?.metrics.profit_factor.value?.toFixed(2) ?? '—'],
  ['夏普比率', s => s.performance?.metrics.sharpe_ratio.value?.toFixed(2) ?? '—'],
  ['交易費稅', s => amount(s.performance?.costs.total)],
  ['滑價影響', s => s.performance ? amount(s.slippage) : '—'],
  ['因滿倉略過', s => s.skipped_orders.filter(o => o.reason_code === 'position_limit').length],
  ['其他未成交', s => s.skipped_orders.filter(o => o.reason_code !== 'position_limit').length],
  ['可計算日 / 交易日', s => s.ready_days + ' / ' + s.days.length],
]

function Decisions({ sample, job }: { sample: ValidationSample, job: ValidationJob }) {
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
    {day.selected.length > 0 ? <div className="sv-scroll" key={day.date}><table aria-label="當日入選名次">
      <thead><tr><th>排名</th><th>代碼</th><th>分數</th><th>分項與門檻</th><th>次日開盤</th></tr></thead>
      <tbody>{day.selected.map(s => <tr key={s.code}>
        <td>{s.rank}</td><td>{s.code} {job.stock_names?.[s.code]}</td><td>{s.score.toFixed(2)}</td>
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
      {!sample.trades.length ? <p>無成交。</p> : <div className="sv-scroll" key={page}>
        <table aria-label="策略驗證成交"><thead><tr>
          {['訊號日', '成交日', '代碼', '方向', '股數', '成交價', '費稅', '滑價', '平倉損益', '原因'].map(v => <th key={v}>{v}</th>)}
        </tr></thead><tbody>
          {sample.trades.slice(page * size, (page + 1) * size).map(t => <tr key={t.stock_code + t.date + t.side}>
            <td>{t.signal_date}</td><td>{t.date}</td><td>{t.stock_code} {t.stock_name}</td>
            <td>{t.side === 'BUY' ? '買入' : '賣出'}</td><td>{t.quantity}</td><td>{t.fill_price ?? t.price}</td>
            <td>{amount(t.fee + t.tax)}</td><td>{amount(t.slippage ?? 0)}</td><td>{amount(t.pnl)}</td>
            <td className="sv-copy">{strategyReason(t.reason)}
              {t.conflicting_day_volume != null && <p className="sv-risk">模擬股數超過全日成交量 {t.conflicting_day_volume.toLocaleString('zh-TW')} 股。</p>}
            </td>
          </tr>)}
        </tbody></table>
      </div>}
      {paging(page, setPage, sample.trades.length)}
      {sample.performance?.open_positions.map(p => <p key={p.stock_code}>
        期末持有 {p.stock_code} {p.stock_name} · {p.quantity} 股 · 未實現 {amount(p.unrealized_pnl)}
      </p>)}
    </details>
  </>
}

function Skipped({ sample, job }: { sample: ValidationSample, job: ValidationJob }) {
  const [page, turn] = useState(0)
  const [showFull, switchList] = useState(false)
  const full = sample.skipped_orders.filter(o => o.reason_code === 'position_limit')
  const other = sample.skipped_orders.filter(o => o.reason_code !== 'position_limit')
  const first = full[0]
  const days = new Set(full.map(o => o.date)).size
  const selected = showFull || !other.length ? full : other
  const size = 30
  if (!selected.length) return null
  return <details>
    <summary>略過的機會&emsp;<span>
      {days > 0 && '有 ' + days + ' 天達到 ' + job.request.max_open_positions + ' 檔上限，略過 ' + full.length.toLocaleString('zh-TW') + ' 次候選。'}
      {!!days && !other.length && '沒有其他未成交。'}
      {!!other.length && (days ? '另有 ' : '有 ') + other.length + ' 筆未成交。'}
    </span></summary>
    {first && <p>共略過 {new Set(full.map(o => o.stock_code)).size} 檔，相同股票可能連日入選。
      {first.available_cash != null && <>{first.date} 首次因達上限略過時，還有 {amount(first.available_cash)} 現金。每次買入用剩餘現金的 {job.request.cash_allocation_pct}%。</>}</p>}
    {other.length > 0 && <p>{[...new Set(other.map(o => o.reason))].map(reason =>
      <span key={reason}>{other.filter(o => o.reason === reason).length} 筆 · {reason} </span>)}</p>}
    {full.length > 0 && other.length > 0 && <div className="sv-actions">
      <button aria-pressed={!showFull} onClick={() => { switchList(false); turn(0) }}>其他未成交</button>
      <button aria-pressed={showFull} onClick={() => { switchList(true); turn(0) }}>滿倉略過</button>
    </div>}
    <div className="sv-scroll" key={(showFull ? 'full' : 'other') + page}>
      <table aria-label="驗證未成交委託"><thead><tr><th>日期</th><th>股票</th><th>方向</th><th>原因</th></tr></thead>
        <tbody>{selected.slice(page * size, (page + 1) * size).map(o => <tr key={o.stock_code + o.date + o.side}>
          <td>{o.date}</td><td>{o.stock_code} {o.stock_name}</td><td>{o.side === 'BUY' ? '買入' : '賣出'}</td><td>{o.reason}</td>
        </tr>)}</tbody>
      </table>
    </div>
    {selected.length > size && <div className="sv-actions">
      <button disabled={!page} onClick={() => turn(page - 1)}>上一頁</button>
      <span>{page + 1} / {Math.ceil(selected.length / size)}</span>
      <button disabled={(page + 1) * size >= selected.length} onClick={() => turn(page + 1)}>下一頁</button>
    </div>}
  </details>
}

function Segment({ sample, index, job, minimum }: { sample: ValidationSample, index: number, job: ValidationJob, minimum: number }) {
  const n = job.request.universe.length
  const unchecked = sample.days.filter(day => day.unchecked_holdings.length)
  const first = unchecked[0]
  const benchmark = sample.benchmark
  return <section className="sv-period" aria-label={sample.label + '明細'}>
    {sample.performance ? <>
      {first && <div className="sv-risk">有 {unchecked.length} 天無法檢查部分持股的賣出條件，回測可能低估風險。
        首次發生在 {first.date} 的 {first.unchecked_holdings[0]}。日線中斷後，需再累積 {minimum} 筆連續有效資料。</div>}
      <ValidationTimeline job={job} sample={sample} index={index}/>
      <Skipped sample={sample} job={job}/>
    </> : <p role="alert">這段缺乏可接續開盤的有效資料，未計算績效。</p>}
    {sample.coverage_gaps.length > 0 && <details>
      <summary>資料缺口&emsp;<span>{n} 檔中有 {sample.coverage_gaps.length} 檔無法全期檢查進場</span></summary>
      <p>其中 {sample.missing_codes} 檔全期無法檢查進場。括號為可計算日數，點選股票可前往個股回測補資料。</p>
      {first && <p>無法檢查退出 · {[...new Set(unchecked.flatMap(day => day.unchecked_holdings))]
        .map(code => job.stock_names?.[code] ?? code).join('、')}</p>}
      <div className="sv-links">{sample.coverage_gaps.map(g => <Link key={g.code} to={'/research?' + new URLSearchParams({
        view: 'backtest', symbol: g.code, candidate_strategy: job.request.strategy_name,
      })}>{job.stock_names?.[g.code]} {g.code}（{g.days} / {sample.days.length}）</Link>)}</div>
    </details>}
    {sample.performance && <details>
        <summary>成本、基準與持倉損益</summary>
        <p>最早可計算日 {sample.first_ready ?? '無'}，可銜接下個開盤的訊號計算日共 {sample.signal_days} 天。</p>
        <p>已實現 {amount(sample.performance.realized_pnl)}，未實現 {amount(sample.performance.unrealized_pnl)}。
          策略手續費 {amount(sample.performance.costs.fees)}，交易稅 {amount(sample.performance.costs.taxes)}，滑價 {amount(sample.slippage)}。</p>
        <p>等額持有在期初將本金平均分給全部 {n} 檔，首日開盤買到 {benchmark.invested_count} 檔。
          {benchmark.remaining_cash != null && <>買入後保留現金 {amount(benchmark.remaining_cash)}，占本金 {percent(benchmark.remaining_cash / job.request.initial_cash)}。</>}
          {!!benchmark.unaffordable_count && <>其中有 {benchmark.unaffordable_count} 檔的預算不足以買入一股及支付手續費。</>}
          等額持有費稅 {amount(benchmark.fees_and_tax)}，滑價 {amount(benchmark.slippage)}。</p>

    </details>}
    <Decisions sample={sample} job={job}/>
    <Transactions sample={sample}/>
  </section>
}

function Directory({ job }: { job: ValidationJob }) {
  const [filter, search] = useState('')
  const [page, turn] = useState(0)
  const rows = job.request.universe.filter(c => (c + ' ' + (job.stock_names?.[c] ?? '')).toLowerCase().includes(filter.toLowerCase().trim()))
  const size = 12
  return <details>
    <summary>股票範圍 · {job.request.universe.length} 檔</summary>
    <label>查詢名稱或代碼<input type="search" value={filter} onChange={e => { search(e.target.value); turn(0) }}/></label>
    <ul className="sv-directory">{rows.slice(page * size, (page + 1) * size).map(code =>
      <li key={code}>{code} {job.stock_names?.[code]} {job.request.exclusions.includes(code) && '（已排除）'}</li>)}</ul>
    {!rows.length ? '找不到符合的股票' : rows.length > size && <div className="sv-actions">
      <button disabled={!page} onClick={() => turn(page - 1)}>上一頁</button>
      {page + 1} / {Math.ceil(rows.length / size)}
      <button disabled={(page + 1) * size >= rows.length} onClick={() => turn(page + 1)}>下一頁</button>
    </div>}
  </details>
}

export function ValidationResults({ report, job }: { report: ValidationReport, job: ValidationJob }) {
  const [index, setIndex] = useState(report.samples.length - 1)
  const settings = useRef<HTMLDialogElement>(null)
  const policy = report.execution_policy
  const split = report.samples.length === 2
  const sample = report.samples[index]
  const { cash_source: source, strategy_title: title, initial_cash: cash } = job.request
  return <>
    <div className="sv-title">
      <h2>{title}</h2>
      <span>{sample.start} 至 {sample.end}</span>
      {source && <span>{source.scope === 'both' ? '一起' : source.scope}</span>}
      <button onClick={() => settings.current?.showModal()}>模擬條件</button>
    </div>
    {split && <div className="sv-actions" role="group" aria-label="前後段比較">
      {report.samples.map((s, i) => <button key={s.label} aria-pressed={i === index}
        onClick={() => setIndex(i)}>{i ? '後段驗證' : '前段測試'}</button>)}
      <span>每段本金 {cash.toLocaleString('zh-TW')} 元，持股分開計算。後段用來檢查同一規則在另一段行情的表現。</span>
    </div>}
    {job.validation_current === false && <p className="sv-risk">這是舊版報告，僅保留供查閱。請重新執行以驗證現行規則。</p>}
    {report.samples.map(s => (s.volume_conflicts || s.benchmark.volume_conflicts) ? <p className="sv-risk" role="alert" key={s.label}>
      {s.start} 至 {s.end} 有模擬成交超過當日總成交量（策略 {s.volume_conflicts ?? 0} 筆、等額持有 {s.benchmark.volume_conflicts ?? 0} 筆）。整份報告不列入策略驗證證據。
    </p> : null)}
    <Segment key={index} sample={sample} index={index} job={job} minimum={report.minimum_history}/>
    <details>
      <summary>{split ? '前後段績效比較' : '進階績效'}</summary>
      <div className="sv-scroll sv-compare"><table aria-label="績效指標">
        <thead><tr><th>衡量項目</th>{split ? <><th>前段測試</th><th>後段驗證</th></> : <th>全期</th>}</tr></thead>
        <tbody>{comparisons.map(([title, metric]) => <tr key={title}><th>{title}</th>
          {report.samples.map(s => <td key={s.label}>{metric(s)}</td>)}
        </tr>)}</tbody>
      </table></div>
      <p>淨報酬含期末持股估值，已反映費稅與滑價。勝率、獲利因子與平均損益只計已平倉交易。破折號代表無法計算。歷史結果不保證未來獲利。</p>
      <p>{report.universe.notice} {split && '反覆用後段資料調整規則，會削弱獨立驗證的意義。'}</p>
    </details>
    <dialog className="sv-settings" ref={settings} aria-label="模擬條件">
      <div className="sv-title"><h3>模擬條件</h3><button onClick={() => settings.current?.close()}>關閉</button></div>
      <p>{title} · {job.request.start_date} 至 {job.request.end_date} · 版本 {job.request.strategy_version}</p>
      <p>{split ? '分兩段各自從零持股開始，後段起日 ' + job.request.split_date : '全期連續模擬'}。起始本金 {amount(cash)}。</p>
      {source && <p>現金快照匯入於 {new Date(source.imported_at).toLocaleString('zh-TW')}{source.stale && '，提交時已超過 48 小時'}。</p>}
      <p>每次用剩餘現金的 {job.request.cash_allocation_pct}%，最多 {job.request.max_open_positions} 檔，單邊滑價 {job.request.slippage_bps / 100}%。</p>
      <p>{job.request.use_exclusions ? '已排除 ' + job.request.exclusions.length + ' 檔' : '未套用個人排除清單。'}</p>
      <Directory job={job}/>
      <details>
        <summary>篩選、排序與成交假設</summary>
        <p>行情讀取時間 {new Date(report.captured_at).toLocaleString('zh-TW')}。含判斷日須有連續 {report.minimum_history} 筆完整日線，
          近 {report.turnover_days} 日每日成交額至少 {amount(report.minimum_turnover)} 且有成交。持倉另行檢查退出。</p>
        <p>每天按進場分數排序取前 {report.shortlist_limit} 名，同分按代碼排序。已有持倉與套用的個人排除名單不再買入，空缺不遞補。次日先賣再按名次配置，持倉已滿或現金不足會拒單。</p>
        <p>{report.ranking.formula} {report.ranking.notice}</p>
        <p>單邊手續費 {Number((policy.fee_rate * 100).toFixed(6))}%，最低 {amount(policy.minimum_fee)}。賣出交易稅 {percent(policy.tax_rate)}。{policy.comparison_note}</p>
        {policy.limitations.map(note => <p key={note}>{note}</p>)}
        <p>夏普比率用每日淨值報酬平均除以母體標準差，再乘以 √252，無風險利率設為 0。小樣本可能造成極端值。</p>
      </details>
    </dialog>
  </>
}
