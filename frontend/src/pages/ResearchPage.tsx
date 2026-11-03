import { Link, useLocation, useSearchParams } from 'react-router-dom'
import { CandidateResearch } from '../components/CandidateResearch'
import { StockAutocompleteInput } from '../components/StockAutocompleteInput'
import { DashboardPage } from './DashboardPage'
import { BacktestsPage } from './BacktestsPage'
import { BacktestComparisonPage } from './BacktestComparisonPage'
import { ResearchWatchlist } from '../components/ResearchWatchlist'
import { useState } from 'react'

export function ResearchPage() {
  const location = useLocation()
  const [params, setParams] = useSearchParams()
  const [draft, setDraft] = useState(params.get('symbol') ?? params.get('candidate_code') ?? '')
  const view = location.pathname === '/backtests/compare' ? 'compare'
    : location.pathname.startsWith('/backtests') ? 'backtest' : params.get('view') ?? 'candidates'
  const tabs = [['candidates', '精選股票'], ['chart', '行情與理由'], ['backtest', '回測驗證'], ['watchlist', '我的關注']]
  function target(nextView: string) {
    const next = new URLSearchParams(params)
    next.set('view', nextView)
    if (!next.get('candidate_code')) next.delete('candidate_batch')
    return `/research?${next}`
  }
  function openStock(code: string) {
    setDraft(code)
    setParams((current) => {
      const next = new URLSearchParams(current)
      next.set('symbol', code); next.set('view', 'chart')
      next.delete('candidate_batch'); next.delete('candidate_code')
      return next
    })
  }
  return <div className="page-grid research-workspace">
    <section className="hero-strip">
      <div><p className="hero-kicker">研究工作臺</p><h2>股票研究</h2>
        <p>從精選理由、行情到回測，在同一個工作臺驗證。精選不代表獲利機率或基本面評等。</p>
        {params.get('candidate_code') || params.get('symbol') ? <p>目前研究：{params.get('candidate_code') ?? params.get('symbol')}</p> : null}
      </div>
      <label>查詢股票<StockAutocompleteInput value={draft} onChange={setDraft} onResolved={(stock) => openStock(stock.code)} placeholder="輸入股票名稱或代碼" /></label>
    </section>
    <nav className="workspace-tabs" aria-label="研究步驟">
      {tabs.map(([key, label]) => <Link key={key} className={view === key ? 'workspace-tab active' : 'workspace-tab'}
        aria-current={view === key ? 'page' : undefined} to={target(key)}>{label}</Link>)}
    </nav>
    {view === 'chart' ? <><DashboardPage key={params.get('symbol') ?? ''} section="market" />
      <details><summary>選股理由與批次</summary><CandidateResearch integrated /></details></>
      : view === 'backtest' ? <BacktestsPage />
        : view === 'compare' ? <BacktestComparisonPage />
          : view === 'watchlist' ? <ResearchWatchlist /> : <CandidateResearch integrated />}
  </div>
}
