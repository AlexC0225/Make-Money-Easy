import { Link, useSearchParams } from 'react-router-dom'
import { useSession } from '../../shared/session/session'
import { SetupPage } from './SetupPage'
import { MembersPage } from './MembersPage'

export function SettingsPage() {
  const { user, localPersonalMode } = useSession()
  const [params] = useSearchParams()
  if (localPersonalMode) return <div className="page-grid">
    <section className="hero-strip"><div><h2>設定</h2>
      <p>查看行情同步進度與歷史資料。實際持股由資產總覽匯入，以下工具使用獨立的模擬帳戶。</p>
      <div className="inline-actions settings-links"><Link to="/investments?view=paper">持倉與模擬</Link><Link to="/investments?view=journal">交易日誌</Link></div>
    </div></section>
    <SetupPage section="data" />
  </div>
  return <div className="page-grid"><section className="hero-strip"><div><h2>設定</h2>
    <p>資料維護與成員管理；個人資金及持倉請到「我的投資」調整。</p></div></section>
    {user?.is_admin ? <><nav className="workspace-tabs" aria-label="管理設定">
      <Link to="/settings" className="workspace-tab">資料同步</Link><Link to="/settings?tab=members" className="workspace-tab">成員管理</Link></nav>
      {params.get('tab') === 'members' ? <MembersPage /> : <SetupPage section="data" />}
    </> : <p>資料同步及成員管理需要管理權限。請聯絡工作區管理者。</p>}
  </div>
}
