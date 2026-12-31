import { DashboardPage } from './DashboardPage'
import { StrategySignalsPage } from '../features/strategies/StrategySignalsPage'
import { SetupPage } from '../features/settings/SetupPage'
import { Link, useSearchParams } from 'react-router-dom'
import { TradeJournal } from '../features/trading/TradeJournal'
import { PersonalAssets } from '../features/portfolio/PersonalAssets'
import { ShareHistory } from '../features/portfolio/ShareHistory'
import { useSession } from '../shared/session/session'
import { HoldingResearchPage } from '../features/holdings/HoldingResearchPage'

export function InvestmentsPage() {
  const [params] = useSearchParams()
  const { localPersonalMode } = useSession()
  const journal = params.get('view') === 'journal'
  if (localPersonalMode && params.get('view') === 'holding') return <HoldingResearchPage />
  if (localPersonalMode && params.get('view') === 'history') return <ShareHistory />
  if (localPersonalMode && !journal && params.get('view') !== 'paper') return <PersonalAssets />
  return <div className="page-grid investment-workspace">
    <section className="hero-strip"><div><p className="hero-kicker">個人投資工作區</p><h2>{localPersonalMode ? '模擬帳戶' : '我的投資'}</h2>
      <p>{localPersonalMode ? '模擬帳戶與個人日誌分開管理，兩者都不會改寫試算表持股與現金。' : '管理資產、持倉、模擬計畫與執行結果。既有持倉持續監控，新入場只採用通過資格的精選。'}</p></div></section>
    <nav className="workspace-tabs" aria-label="投資紀錄">
      <Link aria-current={!journal ? 'page' : undefined} className={journal ? 'workspace-tab' : 'workspace-tab active'} to={localPersonalMode ? '/investments?view=paper' : '/investments'}>持倉與模擬</Link>
      <Link aria-current={journal ? 'page' : undefined} className={journal ? 'workspace-tab active' : 'workspace-tab'} to="/investments?view=journal">交易日誌</Link>
      {localPersonalMode && <Link className="workspace-tab" to="/settings">返回設定</Link>}
    </nav>
    {journal ? <TradeJournal /> : <><DashboardPage section="portfolio" />
    <details className="workspace-details"><summary>資金與持倉設定</summary><SetupPage section="portfolio" /></details>
    <StrategySignalsPage section="personal" /></>}
  </div>
}
