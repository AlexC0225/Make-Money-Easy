import { useEffect, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { useSession } from '../../shared/session/session'
import { StockAutocompleteInput } from '../../shared/ui/StockAutocompleteInput'
import { useDeskPositions } from '../../workspace/scope'
import { coverageRules, useCoverage, type CoverageStock } from './coverage'
import { KLineChart } from './KLineChart'
import { getTechnicals, price } from './technicals'
import { stockLink } from '../strategies/researchStrategy'
import { BreakoutStudy } from '../selection/BreakoutStudy'
import { WatchButton } from './WatchButton'
import './technical-review.css'

export function StockReading({ symbol }: { symbol: string }) {
  const [params, setParams] = useSearchParams()
  const [lookup, setLookup] = useState('')
  const nav = useNavigate()
  const { user, localPersonalMode } = useSession()
  const { scope, held, watching } = useDeskPositions()
  const market = useCoverage()
  const stocks = market.data?.stocks ?? []
  const stock = stocks.find(s => s.code === symbol)
  const selected = params.get('candidate_strategy') ?? ''
  const rule = Object.hasOwn(coverageRules, selected) ? selected :
    stock?.matched_strategies[0] ?? stock?.strategies[0] ?? 'donchian_20_10'
  // The header and the in-page validation link must target the same visible rule.
  useEffect(() => {
    if (!stock || selected === rule) return
    const next = new URLSearchParams(params)
    next.set('candidate_strategy', rule)
    setParams(next, { replace: true })
  }, [stock, selected, rule, params, setParams])
  const query = useQuery({
    queryKey: ['stock-reading', user?.id, symbol, rule], enabled: !!symbol && !market.isPending && !!stock?.history_days,
    queryFn: () => getTechnicals(symbol, rule, '', ''), retry: false, staleTime: 60_000,
  })
  const url = (code: string) => stockLink('chart', params, scope, code)
  function choose(key: string) {
    const next = new URLSearchParams(params)
    next.set('candidate_strategy', key)
    setParams(next, { replace: true })
  }
  const leads = stocks.filter(s => held.has(s.code) || watching.has(s.code))
  const data = query.data
  const item = stock?.signals[rule]
  const aligned = data?.bars.at(-1)?.trade_date === market.data?.as_of
  return <section className="stock-reading">
    <div className="close-line">
      <h1>{stock ? stock.name + ' ' + stock.code : '個股判讀'}</h1>
      <label className="close-search">查詢台股
        <StockAutocompleteInput value={lookup} onChange={setLookup} placeholder="股票名稱或代碼"
          onResolved={s => nav(url(s.code))} /></label>
    </div>
    {market.isPending ? <p role="status">正在核對日線…</p>
      : market.isError ? <p role="alert">無法載入股票範圍。 <button onClick={() => void market.refetch()}>重試</button></p>
      : !stock ? <>
        <h2 className="reading-title">{symbol ? '主檔沒有這個代碼，請重新選擇' : leads.length ? '持股與關注' : '從可分析的台股開始'}</h2>
        {(leads.length ? leads : stocks.filter(s => s.eligible).slice(0, 5)).map(s =>
          <Link className="reading-choice" key={s.code} to={url(s.code)}><strong>{s.code} {s.name}</strong>
            <span>{s.industry}</span><span>{s.eligible ? s.strategies.length + ' 套可判讀' : s.reason}</span></Link>)}
        <Link className="reading-coverage" to="/research?view=coverage">查看全部資料範圍 →</Link>
      </> : <>
        <div className="reading-summary">
          <div><small>{stock.industry} ／ {stock.current ? market.data?.as_of + ' 收盤' : '尚無有效收盤'}</small>
            <strong>{price(stock.close)} <small>TWD</small></strong></div>
          <div><h2>{item ? item.signal === 'BUY' ? '符合 ' + coverageRules[rule] : '尚未符合 ' + coverageRules[rule] : '資料不足，暫無法判讀'}</h2>
            <p>{item?.reason ?? stock.reason}</p></div>
          <WatchButton code={stock.code} />
        </div>
        <div className="close-split">
          <div>
            {query.isFetching && <p role="status">載入日線…</p>}
            {query.error && <p role="alert">{query.error.message} <button onClick={() => void query.refetch()}>重試</button></p>}
            {data?.bars.length ? <><KLineChart review={data} />
              {!aligned && <p className="close-warn">圖表與判讀日期不同，請核對資料更新時間。</p>}</> :
              !query.isFetching && !query.error && <p>暫無可繪製的日線。<Link to="/research?view=coverage">查看資料缺口</Link></p>}
            <small className="reading-note">原始日線，除權息和拆分可能影響判讀。條件符合時仍需核對持有理由。</small>
            <div className="close-actions">
              <Link to={stockLink('revenue', params, scope, symbol)}>月營收</Link>
              <Link to={stockLink('disclosures', params, scope, symbol)}>公司事件</Link>
              <Link to={'/research?view=industry&industry=' + encodeURIComponent(stock.industry)}>同業表現</Link>
              {localPersonalMode && <BreakoutStudy key={scope + stock.code} stock={stock} owner={scope} label="放量突破回測" />}
            </div>
          </div>
          <aside>
            <h2>條件與退出時機</h2>
            {Object.entries(coverageRules).map(([key, label]) => {
              const row = stock.signals[key]
              return <button key={key} className="reading-rule" aria-pressed={rule === key} onClick={() => choose(key)}>
                <span>{label}<b>{row ? row.signal === 'BUY' ? '符合' : '未觸發' : '缺資料'}</b></span>
                <small>{row?.reason ?? '需要 ' + market.data?.strategy_requirements[key] + ' 筆連續有效日線，目前 ' + stock.valid_days + ' 筆'}</small>
              </button>
            })}
            <RuleExit stock={stock} rule={rule} />
            {!stock.selection_strategies.includes(rule) && <small>{stock.selection_reason}</small>}
            <div className="close-actions">
              <Link className="close-cta" to={'/research?view=backtest&symbol=' + symbol + '&candidate_strategy=' + rule + '&owner=' + scope}>帶入策略驗證 →</Link>
              <Link to="/research?view=candidates">今日機會</Link>
            </div>
          </aside>
        </div>
      </>}
  </section>
}

export function RuleExit({ stock, rule }: { stock: CoverageStock; rule: string }) {
  const row = stock.signals[rule]
  if (!row) return null
  return <div className="rule-exit">
    <strong>若依這套規則持有 <span className={row.holding_signal === 'SELL' ? 'close-warn' : ''}>
      {row.holding_signal === 'SELL' ? '已達退出條件' : '尚未觸發退出'}</span></strong>
    <p>{row.exit_rule}</p>
    <small>{row.structure_label} {price(row.structure_level)} 元</small>
  </div>
}
