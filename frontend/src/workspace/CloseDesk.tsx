import { lazy, Suspense } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { coverageRules } from '../features/market/coverage'
import { MarketEvidence } from '../features/market/MarketEvidence'
import { ResearchWatchlist } from '../features/market/ResearchWatchlist'
import { researchStrategy, stockLink, validationContext } from '../features/strategies/researchStrategy'
import { useDeskScope } from './scope'
import { DailyBrief } from './DailyBrief'
import './CloseDesk.css'

const Tape = lazy(() => import('../features/intraday/TradingTape').then(m => ({ default: m.TradingTape })))
const loadMarket = () => import('../features/market/MarketExplorer')
const Industry = lazy(() => loadMarket().then(m => ({ default: m.IndustryExplorer })))
const Coverage = lazy(() => loadMarket().then(m => ({ default: m.CoverageExplorer })))
const Events = lazy(() => loadMarket().then(m => ({ default: m.EventInbox })))
const Stock = lazy(() => import('../features/market/StockReading').then(m => ({ default: m.StockReading })))
const DailyIdeas = lazy(() => import('../features/selection/DailyIdeas.tsx').then(m => ({ default: m.DailyIdeas })))
const Picks = lazy(() => import('../features/selection/SelectionWorkspace').then(m => ({ default: m.SelectionWorkspace })))
const TWTest = lazy(() => import('../features/backtests/BacktestsPage').then(m => ({ default: m.BacktestsPage })))
const Compare = lazy(() => import('../features/backtests/BacktestComparisonPage').then(m => ({ default: m.BacktestComparisonPage })))
const Replay = lazy(() => import('../features/strategies/StrategyValidation').then(m => ({ default: m.StrategyValidation })))
const US = lazy(() => import('../features/market/USResearch').then(m => ({ default: m.USResearch })))

const pages: Record<string, string> = {
  industry: '產業強弱', revenue: '基本面', disclosures: '事件',
  chart: '個股判讀', coverage: '資料範圍', us: '美股研究',
}
const tests: Record<string, string> = { backtest: '台股個股回測', validation: '台股逐日選股', 'us-backtest': '美股個股回測' }
const descriptions: Record<string, string> = {
  donchian_20_10: '收盤突破前 20 日高點，跌破前 10 日低點退出。',
  sma200_trend: '收盤高於 200 日均線，回到均線或以下退出。',
  momentum_12_1: '比較 21 日前與 252 日前收盤，報酬為正時進場，回到零或以下退出。',
}

function StrategyLab({ view, symbol }: { view: string; symbol: string }) {
  const [params] = useSearchParams()
  const { scope } = useDeskScope()
  const rule = researchStrategy(params, false)
  const target = (mode: string, key: string) => {
    if (mode === 'us-backtest' && view === mode) {
      const next = validationContext('/research', params, scope)
      next.set('candidate_strategy', key)
      return '/research?' + next
    }
    const query = new URLSearchParams({ view: mode, candidate_strategy: key, owner: scope })
    const sameMarket = (mode === 'us-backtest') === (view === 'us-backtest')
    if (symbol && sameMarket && (mode === 'us-backtest' ? /^[a-z]/i : /^\d/).test(symbol)) {
      query.set('symbol', symbol)
      const origin = params.get('origin')
      if (origin === 'opportunity' || origin === 'event') {
        query.set('origin', origin === 'event' || !params.has('candidate_strategy') ? 'event' : 'opportunity')
      }
    }
    return '/research?' + query
  }
  if (view === 'compare') return <Compare />
  return <div className="strategy-lab">
    <div className="close-line">
      <h1>策略驗證</h1>
      <nav className="close-tabs" aria-label="驗證方式">
        {Object.entries(tests).map(([mode, label]) => <Link to={target(mode, rule)} key={mode}
          aria-current={mode === view ? 'page' : undefined}>{label}</Link>)}
      </nav>
    </div>
    <div className="lab-rules" aria-label="選擇規則">
      {Object.entries(coverageRules).map(([key, title]) => <Link key={key} aria-current={key === rule ? 'true' : undefined}
        to={target(view, key)}><strong>{title}</strong><small>{descriptions[key]}</small></Link>)}
    </div>
    <div key={view} className="lab-work">
      {view === 'validation' ? <Replay /> : view === 'us-backtest' ? <US lab /> : <TWTest />}
    </div>
  </div>
}

export function CloseDesk({ requested, symbol }: { requested: string; symbol: string }) {
  const [params] = useSearchParams()
  const { scope } = useDeskScope()
  const industry = params.get('candidate_industry')
  const view = requested === 'candidates' && industry ? 'industry' : requested
  const lab = Object.hasOwn(tests, view) || view === 'compare'
  const target = (key: string) => stockLink(key, params, scope, view === 'us' ? '' : symbol)
  return <div className="page-grid research-workspace close-desk">
    {Object.hasOwn(pages, view) && <nav className="close-tabs" aria-label="市場研究工具">
      {Object.entries(pages).map(([key, label]) => <Link key={key} to={target(key)}
        aria-current={view === key ? 'page' : undefined}>{label}</Link>)}
    </nav>}
    <Suspense fallback={<p role="status">正在載入…</p>}>
      {lab ? <StrategyLab view={view} symbol={symbol} />
        : view === 'intraday' ? <Tape /> : view === 'industry' ? <Industry /> : view === 'coverage' ? <Coverage />
        : view === 'revenue' ? <MarketEvidence view="revenue" symbol={symbol} scope={scope} />
        : view === 'disclosures' ? <Events />
        : view === 'candidates' ? params.get('list') === 'ranked' ? <Picks /> : <DailyIdeas key={scope} />
        : view === 'chart' ? <Stock key={symbol} symbol={symbol} /> : view === 'us' ? <US />
        : view === 'watchlist' ? <ResearchWatchlist /> : <DailyBrief />}
    </Suspense>
  </div>
}
