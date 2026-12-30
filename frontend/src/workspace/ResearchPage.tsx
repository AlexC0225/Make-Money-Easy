import { Link, useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { api } from '../api'
import { useSession } from '../shared/session/session'
import { CandidateResearch } from '../features/selection/CandidateResearch'
import { StockAutocompleteInput } from '../shared/ui/StockAutocompleteInput'
import { DashboardPage } from './DashboardPage'
import { ResearchWatchlist } from '../features/market/ResearchWatchlist'
import { MarketBreadth } from '../features/market/MarketBreadth'
import { MarketEvidence } from '../features/market/MarketEvidence'
import { researchStrategy } from '../features/strategies/researchStrategy'
import './DecisionDesk.css'
import { lazy, Suspense, useState } from 'react'

const BacktestsPage = lazy(() => import('../features/backtests/BacktestsPage').then(module => ({ default: module.BacktestsPage })))
const BacktestComparisonPage = lazy(() => import('../features/backtests/BacktestComparisonPage').then(module => ({ default: module.BacktestComparisonPage })))
const StrategyValidation = lazy(() => import('../features/strategies/StrategyValidation').then(module => ({ default: module.StrategyValidation })))
const USResearch = lazy(() => import('../features/market/USResearch').then(module => ({ default: module.USResearch })))
const SelectionWorkspace = lazy(() => import('../features/selection/SelectionWorkspace').then(module => ({ default: module.SelectionWorkspace })))

export function ResearchPage() {
  const location = useLocation()
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const { resultId } = useParams()
  const { user, localPersonalMode } = useSession()
  const resultNumber = resultId && /^\d+$/.test(resultId) && Number(resultId) > 0 ? Number(resultId) : null
  const result = useQuery({ queryKey: ['backtest-detail', user?.id, resultNumber],
    queryFn: () => api.getBacktest(resultNumber!), enabled: resultNumber !== null, retry: false })
  const selectedCode = params.get('candidate_code') ?? params.get('symbol')
    ?? (result.data && !result.data.is_portfolio ? result.data.stock_code : '')
  const [draft, setDraft] = useState({ value: selectedCode, code: selectedCode })
  const view = location.pathname === '/backtests/compare' ? 'compare'
    : location.pathname.startsWith('/backtests') ? 'backtest' : params.get('view') ?? 'candidates'
  const strategyViews = [['validation', '策略驗證'], ['backtest', '回測驗證']]
  const classic = params.get('mode') === 'classic' || [...params.keys()].some(key => key.startsWith('candidate_'))
  const marketViews = [['market', '市場總覽'], ['revenue', '基本面'], ['disclosures', '事件'], ['candidates', '精選股票'], ['chart', '行情與理由'], ['us', '美股研究']]
  const tabs = !localPersonalMode
    ? [['market', '市場總覽'], ['candidates', '精選股票'], ['chart', '行情與理由'], ['backtest', '回測驗證'], ['validation', '策略驗證'], ['us', '美股研究'], ['watchlist', '我的關注']]
    : view === 'watchlist' ? [] : ['backtest', 'validation', 'compare'].includes(view) ? strategyViews : marketViews
  function target(nextView: string) {
    if (view === 'us' && nextView !== 'us') return `/research?view=${nextView}`
    if (nextView === 'us' && view !== 'us') return '/research?view=us'
    const next = new URLSearchParams(params)
    next.set('view', nextView)
    if (next.has('candidate_batch')) next.set('candidate_strategy', researchStrategy(params))
    if (selectedCode) next.set('symbol', selectedCode)
    if (next.get('candidate_code')) next.set('symbol', next.get('candidate_code')!)
    if (!next.get('candidate_code')) next.delete('candidate_batch')
    return `/research?${next}`
  }
  function openStock(code: string) {
    setDraft({ value: code, code })
    const next = new URLSearchParams(params)
    next.set('symbol', code); next.set('view', 'chart')
    next.delete('candidate_batch'); next.delete('candidate_code')
    next.delete('job')
    navigate(`/research?${next}`)
  }
  return <div className="page-grid research-workspace">
    {!localPersonalMode && <section className="hero-strip">
      <div><p className="hero-kicker">研究工作臺</p><h2>股票研究</h2>
        <p>{view === 'us' ? '美股以美元及美國市場日線獨立研究。' : '台股市場、精選與策略驗證。切換到美股研究可查詢美元標的。'}</p>
        {view !== 'us' && selectedCode ? <p>目前研究：{selectedCode}</p> : null}
      </div>
      {view !== 'us' && <label>查詢股票<StockAutocompleteInput value={draft.code === selectedCode ? draft.value : selectedCode}
        onChange={(value) => setDraft({ value, code: selectedCode })} onResolved={(stock) => {
          if (stock.code !== selectedCode) openStock(stock.code)
        }} placeholder="輸入股票名稱或代碼" /></label>}
    </section>}
    {tabs.length > 0 && <nav className="workspace-tabs" aria-label="研究步驟">
      {tabs.map(([key, label]) => <Link key={key} className={view === key ? 'workspace-tab active' : 'workspace-tab'}
        aria-current={view === key ? 'page' : undefined} to={target(key)}>{label}</Link>)}
    </nav>}
    <Suspense key={view} fallback={<p role="status">載入研究工具中…</p>}>
      {view === 'us' ? <USResearch key={params.get('symbol') ?? ''} />
        : view === 'chart' ? <><DashboardPage key={params.get('symbol') ?? ''} section="market"
        onSymbolSelected={(code) => { if (code !== selectedCode) openStock(code) }} />
        <details><summary>選股理由與批次</summary><CandidateResearch integrated focusedCode={selectedCode || undefined} /></details></>
        : view === 'market' ? <MarketBreadth />
          : view === 'revenue' || view === 'disclosures' ? <MarketEvidence key={view + selectedCode} view={view} symbol={selectedCode} />
          : view === 'validation' ? <StrategyValidation />
            : view === 'backtest' ? <BacktestsPage />
              : view === 'compare' ? <BacktestComparisonPage />
                : view === 'watchlist' ? <ResearchWatchlist />
                  : localPersonalMode && !classic ? <SelectionWorkspace />
                    : <>{localPersonalMode && <Link to="/research?view=candidates">返回五路選股</Link>}
                      <CandidateResearch integrated /></>}
    </Suspense>
  </div>
}
