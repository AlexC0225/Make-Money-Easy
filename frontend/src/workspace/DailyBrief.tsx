import { Link } from 'react-router-dom'
import { ArrowRight, ChevronRight } from 'lucide-react'
import { useOpportunities } from '../features/selection/selection'
import { holdingKey, useHoldingInsights } from '../features/holdings/holdingInsights'
import { useMarketEvents } from '../features/market/coverage'
import { ScopePicker } from './ScopePicker'

export function DailyBrief() {
  const { owners, scope, positions, held, watching, assets, coverage, ordered, loading, incomplete } = useOpportunities()
  const snapshot = assets.data?.snapshot
  const readings = useHoldingInsights(snapshot?.imported_at)
  const events = useMarketEvents()
  const market = coverage.data
  const today = events.data?.end_date
  const notices = events.data?.rows.filter(row => (held.has(row.symbol) || watching.has(row.symbol))
    && row.announced_at.startsWith(today ?? '')) ?? []
  const local = positions.filter(item => item.position.currency === 'TWD')
  const alerts = local.filter(item => readings.insights[holdingKey(item.owner, item.position)]?.level === 'warning')
  const unknown = local.filter(item => !['warning', 'normal'].includes(readings.insights[holdingKey(item.owner, item.position)]?.level ?? ''))
  const cash = (currency: 'TWD' | 'USD') => owners.reduce((sum, owner) =>
    sum + (snapshot?.summaries[owner].cash[currency] ?? 0), 0).toLocaleString('zh-TW', { maximumFractionDigits: 2 })
  const pending = assets.isPending || readings.loading || events.isPending || loading
  const missing = !snapshot || assets.isError || assets.data?.stale || readings.failed || unknown.length ||
    incomplete || events.isError || !events.data?.live_available || coverage.isError || market?.warning
  const headline = pending ? '正在核對持股、公告和日線…'
    : alerts.length ? '先確認 ' + alerts.length + ' 筆跌破支撐的持股。'
    : notices.length ? '今天有 ' + notices.length + ' 則與你相關的公告。'
    : missing ? '部分資料待核對，請先確認涵蓋範圍。'
    : '台股持倉未觸發支撐警示，今天沒有相關公告。'
  return <section className="brief">
    <div className="close-line"><h1>今日盤後</h1><ScopePicker /></div>
    <div className="brief-lede">
      <div>
        <small>{market?.as_of ?? '日期待確認'} 台股收盤</small>
        <h2 aria-live="polite">{headline}</h2>
        {snapshot ? <p>現金 {cash('TWD')} TWD ／ {cash('USD')} USD
          {assets.data?.stale && <span className="close-warn"> 快照超過 48 小時</span>}</p>
          : !assets.isPending && <Link to="/investments">資產快照無法核對，查看匯入狀態 →</Link>}
      </div>
      <Link className="brief-range" to="/research?view=coverage">
        <span>資料範圍 <ArrowRight size={15} /></span>
        {market ? <><strong>{market.eligible.toLocaleString()} <small>檔可判讀</small></strong>
          <small>{market.collected.toLocaleString()} 檔有日線 · {market.total.toLocaleString()} 檔主檔</small></> : <small>查看資料狀態</small>}
      </Link>
    </div>
    {market?.warning && <p role="status" className="close-warn">{market.warning}</p>}
    <div className="brief-step">
      <div><b>01</b> 持股 <small>約 3 分鐘</small></div>
      <div>
        {alerts.map(({ owner, position }) => {
          const row = readings.insights[holdingKey(owner, position)]
          return <Link className="brief-alert" key={owner + position.symbol}
            to={'/investments?owner=' + scope + (scope === 'both' ? '&account=' + owner : '') + '&detail=TWD:' + position.symbol}>
            {owner} · {row.name} {position.symbol} 收盤 {row.close}，跌破前 20 日低點 {row.support}
            {row.plan?.invalidation && <small>原定失效條件 {row.plan.invalidation}</small>}
          </Link>
        })}
        {!alerts.length && <strong>{readings.loading ? '核對持股中…' : !snapshot || readings.failed ? '無法核對持股'
          : local.length === 0 ? '目前沒有台股部位' : '已核對的台股未跌破前 20 日低點'}</strong>}
        <p>{unknown.length > 0 && <span className="close-warn">{unknown.length} 筆缺少有效日線 </span>}
          美股另按需查詢，不計入台股警示。</p>
      </div>
      <Link to={'/investments?owner=' + scope}>確認持股 <ChevronRight size={15} /></Link>
    </div>
    <div className="brief-step">
      <div><b>02</b> 事件 <small>約 4 分鐘</small></div>
      <div><strong>{events.isPending ? '核對公告中…' : notices.length
        ? notices[0].name + ' ' + notices[0].subject : '已收錄的今日公告中未找到持股或關注標的'}</strong>
        <p>{notices.length > 0 && '共 ' + notices.length + ' 則相關公告。'}
          {events.isError ? '公告來源暫時無法使用。' : events.data?.warning || '可查近七天已收錄的公司原文。'}</p></div>
      <Link to="/research?view=disclosures">查看事件 <ChevronRight size={15} /></Link>
    </div>
    <div className="brief-step">
      <div><b>03</b> 機會 <small>約 5 分鐘</small></div>
      <div><strong>{loading ? '正在核對策略條件…' : !market || market.warning ? '缺少最新行情，暫停判讀'
        : ordered.length ? ordered.slice(0, 3).map(s => s.name).join('、') : '目前沒有符合條件的標的'}</strong>
        <p>{market && !market.warning && !loading && '從 ' + market.selection_eligible + ' 檔可選股票中，有 ' +
          market.matched + ' 檔符合至少一套規則。'}先看最多三檔，再決定是否加入關注。</p>
        {incomplete && <small>部分個人排序資料尚未就緒，請核對最新清單。</small>}
      </div>
      <Link to="/research?view=candidates">看入選理由 <ChevronRight size={15} /></Link>
    </div>
  </section>
}
