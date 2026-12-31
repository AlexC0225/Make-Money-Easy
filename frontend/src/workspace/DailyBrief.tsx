import { Link, useSearchParams } from 'react-router-dom'
import { PulseEvents } from '../features/market/PulseEvents'
import {
  count, percent, turnover, useMarketPulse, volumeText,
  type MarketPulse, type PulseIndustry, type PulseMember, type USMovers,
} from '../features/market/marketPulse'
import './MarketPulse.css'

// Back from a stock should restore the market snapshot without replaying each filter click.
function usePulseFilter(key: 'market' | 'industry' | 'event') {
  const [params, setParams] = useSearchParams()
  function change(value: string) {
    const next = new URLSearchParams(params)
    if (value) next.set(key, value)
    else next.delete(key)
    setParams(next, { replace: true })
  }
  return [params.get(key), change] as const
}

function Sources({ market, us }: { market: MarketPulse | USMovers; us: boolean }) {
  const { as_of, expected, sources } = market
  const labels = us ? ['Yahoo 漲幅榜', '成交活躍榜'] : ['證交所', '櫃買中心日報']
  return <small className="pulse-end">
    {us ? '紐約' : '台北'} {as_of ? <><time dateTime={as_of}>{as_of}</time> 收盤</> : '收盤待核對'}
    {expected && expected !== as_of && '（應有 ' + expected + '）'}
    {sources.map((url, i) => <span key={url}> · <a href={url} target="_blank" rel="noreferrer">{labels[i]} ↗</a></span>)}
  </small>
}

function Breadth({ data }: { data: MarketPulse }) {
  const { up, flat, down, compared } = data
  if (!compared || up == null || flat == null || down == null) return null
  const quantity = (n: number | null) => n == null ? '—' : count(n) + ' 檔'
  return <div className="pulse-wide">
    <div>
      <small>上漲家數占比 · {count(compared)} 檔可比較</small>
      <div className="pulse-row">
        <strong className="pulse-number">{(100 * up / compared).toFixed(1)}%</strong>
        <small>上漲 {count(up)}&emsp;平盤 {count(flat)}&emsp;下跌 {count(down)}</small>
      </div>
      <div className="pulse-stripe" aria-hidden="true">
        {up > 0 && <i className="is-up" style={{ flex: up }} />}
        {flat > 0 && <i className="is-flat" style={{ flex: flat }} />}
        {down > 0 && <i className="is-down" style={{ flex: down }} />}
      </div>
    </div>
    <div className="pulse-metrics">
      <span>成交額<strong>{turnover(data.turnover)}</strong></span>
      <span>放量<strong>{quantity(data.volume_count)}</strong></span>
      <span>突破<strong>{quantity(data.breakout_count)}</strong></span>
      <span>兩者符合<strong>{quantity(data.both_count)}</strong></span>
    </div>
  </div>
}

function signal(row: PulseMember) {
  if (row.breakout == null || row.surge == null) return '連續日線不足 21 筆，暫無法判斷量價。'
  if (row.breakout) return row.surge ? '收盤突破前 20 日高點，量價同時轉強。' : '價格突破，量比尚未達 1.5 倍。'
  return row.surge ? '成交量放大，收盤尚未突破前 20 日高點。' : '尚未放量或突破前 20 日高點。'
}

function Leaders({ rows, us = false }: { rows: PulseMember[]; us?: boolean }) {
  return <div className="pulse-leaders">
    {rows.slice(0, 3).map(row => <Link key={row.code}
      to={'/research?view=' + (us ? 'us' : 'chart') + '&symbol=' + encodeURIComponent(row.code)}>
      <div className="pulse-row">
        <strong>{row.name}{row.name !== row.code && <small> · {row.code}</small>}</strong>
        <span className={row.change > 0 ? 'pulse-up' : row.change < 0 ? 'pulse-down' : ''}>{percent(row.change)}</span>
        <small>{volumeText(row.volume_ratio)}</small>
        <span className="pulse-end">個股判讀 →</span>
      </div>
      <p>收盤 {row.close.toLocaleString('zh-TW', { maximumFractionDigits: 4 })} {us ? '美元' : '元'}，{signal(row)}</p>
    </Link>)}
  </div>
}

function Industries({ sectors }: { sectors: PulseIndustry[] }) {
  const [selected, setSelected] = usePulseFilter('industry')
  const active = sectors.find(row => row.industry === selected) ?? sectors[0]
  if (!active) return null
  const max = Math.max(...sectors.map(row => Math.abs(row.median_return))) || 1
  return <div className="pulse-split">
    <div>
      <div className="pulse-row"><h2>產業強弱</h2><small className="pulse-end">漲跌中位數 · 上漲／可比</small></div>
      <div className="pulse-sectors" role="group" aria-label="選擇產業">
        {sectors.map(row => <button type="button" key={row.industry}
          aria-pressed={active.industry === row.industry} onClick={() => setSelected(row.industry)}>
          <strong>{row.industry}</strong>
          <span className="pulse-axis" aria-hidden="true">
            <i className={row.median_return < 0 ? 'pulse-left' : ''}
              style={{ width: Math.abs(row.median_return) / max * 50 + '%' }} />
          </span>
          <span className={row.median_return > 0 ? 'pulse-up' : row.median_return < 0 ? 'pulse-down' : ''}>{percent(row.median_return)}</span>
          <small>{row.up} / {row.count}</small>
        </button>)}
      </div>
    </div>
    <div aria-live="polite">
      <div className="pulse-row">
        <h2>{active.industry}&emsp;{percent(active.median_return)}</h2>
        <small className="pulse-end">產業成分 · 漲跌幅排序</small>
      </div>
      <Leaders rows={active.leaders} />
      <div className="pulse-row">
        <Link to={'/research?view=industry&industry=' + encodeURIComponent(active.industry)}>深入研究產業成分 →</Link>
        <small>僅上市普通股</small>
      </div>
    </div>
  </div>
}

function Taiwan({ data }: { data: MarketPulse }) {
  return <>
    <Breadth data={data} />
    <Industries sectors={data.industries} />
    <div className="pulse-row pulse-range">
      <small>可比較 {count(data.compared)} / {count(data.total)} 檔。
        量比與突破需連續 21 個交易日，符合資料要求 {count(data.history_count)} 檔。</small>
    </div>
    {data.issue && <p className="close-warn" role="status">{data.issue}</p>}
    {data.gaps.length > 0 && <details className="pulse-gaps">
      <summary>核對 {data.gaps.length} 個交易日的資料缺口</summary>
      {data.gaps.map(gap => <small key={gap.date}>{gap.date}&emsp;{count(gap.missing)} 檔缺少有效日線</small>)}
    </details>}
  </>
}

function US({ data, back }: { data: USMovers; back: () => void }) {
  const checked = data.leaders.filter(row => row.volume_ratio != null)
  const joint = checked.filter(row => row.breakout && row.surge).length
  return <div className="pulse-us">
    {data.issue && <p className="close-warn" role="status">{data.issue}</p>}
    {data.leaders.length ? <>
      <h2>{checked.length ? checked.length + ' 檔可判讀的異動股中，' + joint + ' 檔放量突破' : '連續日線不足，暫停量價判讀'}</h2>
      <p>{data.scope} 共 {data.total} 檔，{data.compared} 檔可比較漲跌。依量比、漲幅排序，最多列出前三檔。</p>
      <Leaders rows={data.leaders} us />
    </> : <>
      <p>{data.issue ? '暫停美股排名，仍可查看台股。' : '異動榜中沒有符合條件的上漲標的。'}</p>
      <button type="button" onClick={back}>回到台股</button>
    </>}
  </div>
}

export function DailyBrief() {
  const [market, setMarket] = usePulseFilter('market')
  const [event, setEvent] = usePulseFilter('event')
  const us = market === 'US'
  const { data, isPending, isError, isFetching, refetch } = useMarketPulse()
  return <section className="market-pulse" aria-labelledby="market-pulse-title">
    <h1 id="market-pulse-title">市場盤後</h1>
    <div className="pulse-row pulse-bar">
      <div role="group" aria-label="切換市場" className="pulse-row">
        <button type="button" aria-pressed={!us} onClick={() => setMarket('')}>台股 · 上市與上櫃</button>
        <button type="button" aria-pressed={us} onClick={() => setMarket('US')}>美股 · 異動榜</button>
      </div>
      {data && <Sources market={us ? data.us : data} us={us} />}
    </div>
    {isPending && <p role="status">正在核對收盤資料…</p>}
    {isError && <div role="status" className="pulse-row">
      <span className="close-warn">市場摘要暫時無法更新。{data && '以下為先前取得的資料。'}</span>
      <button type="button" disabled={isFetching} onClick={() => refetch()}>重試市場摘要</button>
    </div>}
    {data && (us ? <US data={data.us} back={() => setMarket('')} /> : <Taiwan data={data} />)}
    {!us && <PulseEvents value={event} onChange={setEvent} />}
    <div className="pulse-row pulse-foot">
      <small>放量採前 20 日均量的 1.5 倍，突破以收盤高於前 20 日最高價判斷。排行只供研究。</small>
      <Link className="close-cta pulse-end" to="/research?view=candidates">查看今日機會 →</Link>
    </div>
  </section>
}
