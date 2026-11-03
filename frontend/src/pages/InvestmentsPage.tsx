import { DashboardPage } from './DashboardPage'
import { StrategySignalsPage } from './StrategySignalsPage'
import { SetupPage } from './SetupPage'

export function InvestmentsPage() {
  return <div className="page-grid investment-workspace">
    <section className="hero-strip"><div><p className="hero-kicker">個人投資工作區</p><h2>我的投資</h2>
      <p>管理資產、持倉、模擬計畫與執行結果。既有持倉持續監控，新入場只採用通過資格的精選。</p></div></section>
    <DashboardPage section="portfolio" />
    <details className="workspace-details"><summary>資金與持倉設定</summary><SetupPage section="portfolio" /></details>
    <StrategySignalsPage section="personal" />
  </div>
}
