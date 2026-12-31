import { useQuery } from '@tanstack/react-query'
import { useEffect, useMemo, useRef, useState } from 'react'
import { validationApi, type MarketIndex, type ValidationJob, type ValidationSample } from '../../../api/strategyValidation'
import { EquityChart } from './EquityChart'
import { TradeReplay } from './TradeReplay'
import { Holdings } from './Holdings'
import { number, pct, rangeStart, short, timeline, type Event, type Position, type Timeline } from './timeline'
import './timeline.css'

const options = { '0050': '0050', TAIEX: '加權指數', equal: '等額持有', none: '關閉比較' }
type Choice = keyof typeof options
type Props = { job: ValidationJob, index: number, sample: ValidationSample }

function Performance({ sample, data }: { sample: ValidationSample, data: Timeline }) {
  const p = sample.performance!
  const { curve, firstCash, worst, high, low, payoff, positions, wins, losses } = data
  const final = curve.at(-1)!.equity
  const unavailable = !p.closed_trade_count ? '尚未平倉' : wins ? '沒有虧損交易' : '沒有獲利交易'
  return <dl className="tl-metrics">
    <div><dt>期末資產</dt><dd>{number(final, 0)} <small>TWD</small></dd><small>本金 {number(firstCash)}</small></div>
    <div><dt>扣成本後報酬</dt><dd>{pct(p.metrics.total_return.value)}</dd><small>{number(final - firstCash, 2, true)} 元</small></div>
    <div><dt>最大回撤</dt><dd>{pct(worst)}</dd>
      <small>{worst ? short(curve[high].date) + ' → ' + short(curve[low].date) : '未曾回落'}</small></div>
    <div><dt>勝率</dt><dd>{pct(p.metrics.win_rate.value).replace('+', '')}</dd>
      <small>{wins} 勝 · {losses} 負{p.closed_trade_count > wins + losses && ' · ' + (p.closed_trade_count - wins - losses) + ' 平'}</small></div>
    <div><dt>盈虧比</dt><dd>{payoff?.toFixed(2) ?? '—'}</dd>
      <small>{payoff == null ? unavailable : '平均賺 ÷ 平均賠'}</small></div>
    <div><dt>完成交易</dt><dd>{p.closed_trade_count} 筆</dd><small>買 {positions.length} 筆 · 持有 {p.open_positions.length} 檔</small></div>
  </dl>
}

export function ValidationTimeline({ job, index, sample }: Props) {
  const [choice, compare] = useState<Choice>('0050')
  const [months, zoom] = useState(0)
  const [selected, select] = useState<{ item: Position, group?: Event[] }>()
  const [size, measure] = useState({ width: 0, compact: false })
  const chart = useRef<HTMLDivElement>(null)
  const dialog = useRef<HTMLDialogElement>(null)
  const data = useMemo(() => timeline(sample), [sample])
  const { curve, positions, firstCash } = data
  const first = rangeStart(data, months)
  const visible = positions.filter(t => t.to >= first)
  const current = selected && visible.includes(selected.item) ? selected.item : visible[0]
  const market = choice === '0050' || choice === 'TAIEX'
  const reference = useQuery({
    queryKey: ['strategy-validation', 'reference', job.id, index, choice],
    queryFn: () => validationApi.reference(job.id, index, choice as MarketIndex),
    enabled: market, retry: false, staleTime: 300000,
  })
  const values = choice === 'equal' && sample.benchmark.invested_count ? curve.map(d => d.benchmark)
    : market && reference.data?.values?.length === curve.length ? reference.data.values : undefined
  const base = values && values.at(-1)! / firstCash - 1
  const result = curve.at(-1)!.equity / firstCash - 1
  const delta = base != null ? (result - base) * 100 : 0
  const label = options[choice]
  function choose(item: Position, group?: Event[]) {
    select({ item, group })
    if (size.compact && !dialog.current?.open) dialog.current?.showModal()
  }
  useEffect(() => {
    const el = chart.current!
    const observer = new ResizeObserver(([entry]) => {
      const compact = el.parentElement!.clientWidth <= 950
      measure({ width: entry.contentRect.width, compact })
      if (!compact) dialog.current?.close()
    })
    observer.observe(el)
    return () => observer.disconnect()
  }, [])
  const replay = current && <TradeReplay jobId={job.id} strategy={job.request.strategy_name} index={index}
    sample={sample} data={data} positions={visible} item={current} group={selected?.group}
    onSelect={choose} close={size.compact ? () => dialog.current?.close() : undefined} />
  return <div className="tl">
    <Performance data={data} sample={sample}/>
    <div className="tl-layout" onKeyDown={e => {
      if (!current || e.altKey || e.ctrlKey || e.metaKey || !(e.target instanceof HTMLButtonElement)) return
      if (!e.target.closest('.tl-track, .tl-mark, .tl-replay, .sv-scroll')) return
      if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return
      const next = visible[visible.indexOf(current) + (e.key === 'ArrowLeft' ? -1 : 1)]
      if (next) { e.preventDefault(); choose(next) }
    }}>
      <div className="tl-graph" ref={chart}>
        <div className="tl-flex tl-head">
          <h3>資產走勢</h3>
          <div className="tl-range">
            {[1, 3, 0].map(n => <button key={n} aria-pressed={months === n} onClick={() => {
              zoom(n)
              const start = rangeStart(data, n)
              select(current && current.to >= start ? { item: current } : undefined)
            }}>{n ? '近 ' + n + ' 月' : '全期'}</button>)}
          </div>
          <label>比較基準<select aria-label="比較基準" value={choice} onChange={e => compare(e.target.value as Choice)}>
            {Object.entries(options).map(([value, title]) => <option key={value} value={value}>{title}</option>)}
          </select></label>
        </div>
        <div className="tl-legend" aria-live="polite">
          <span className="tl-series">策略 {pct(result)}</span>
          {base != null ? <>
            <span className="tl-series tl-compare">{label} {pct(base)}</span>
            {!!positions.length && <b title="以未四捨五入的報酬率計算差距">{Math.abs(delta) < .005 ? '持平' : (delta > 0 ? '領先 ' : '落後 ') + Math.abs(delta).toFixed(2) + ' 個百分點'}</b>}
          </> : choice !== 'none' && (market && reference.isFetching ? <span>讀取{label}中…</span>
            : <span>{label} · {reference.data?.unavailable ?? (market ? '無法載入同期資料。' : '沒有買到股票。')}
              {market && <button onClick={() => void reference.refetch()}>重試</button>}</span>)}
        </div>
        {size.width > 0 && <EquityChart data={data} current={current} label={label} first={first}
          values={values} width={size.width} onSelect={choose}/>}
        <Holdings positions={visible} current={current} data={data} first={first} width={size.width}
          onSelect={choose} onPage={item => select({ item })}/>
        {choice !== 'none' && <small className="tl-source">{market ? reference.data && reference.data.source + ' · ' + reference.data.note
          : <>原回測基準 · 首日預算平均分給 {job.request.universe.length} 檔，買到 {sample.benchmark.invested_count} 檔，
            {sample.benchmark.remaining_cash != null ? '本金的 ' + (100 * sample.benchmark.remaining_cash / firstCash).toFixed(2) + '% 留作現金。'
              : '剩餘現金保留至期末。'}</>}</small>}
      </div>
      {size.compact ? <dialog ref={dialog} aria-label="交易詳情" onClick={e => {
        if (e.target === e.currentTarget) dialog.current?.close()
      }}>{replay}</dialog> : replay ?? <div className="tl-replay"><h3>交易回放</h3>
        <p>{positions.length ? '所選時段沒有交易，切回全期查看先前的買賣。' : '這段期間沒有模擬成交。'}</p></div>}
    </div>
  </div>
}
