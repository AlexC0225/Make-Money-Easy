import { useEffect, useState, type ReactElement } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import {
  BriefcaseBusiness,
  LineChart,
  ListChecks,
  LoaderCircle,
  LogOut,
  X,
} from 'lucide-react'
import { Link, Navigate, NavLink, Route, Routes } from 'react-router-dom'

import { api } from './api'
import { isApiError } from './api/client'
import { SessionProvider } from './components/SessionProvider'
import { useSession } from './lib/session'
import {
  clearActiveSyncRun,
  getActiveSyncRun,
  getActiveUserId,
  subscribeStorageUpdated,
  type ActiveSyncRun,
} from './lib/storage'
import { DashboardPage } from './pages/DashboardPage'
import { LoginPage } from './pages/LoginPage'
import { MarketPage } from './pages/MarketPage'
import { MembersPage } from './pages/MembersPage'
import { SetupPage } from './pages/SetupPage'
import { StrategySignalsPage } from './pages/StrategySignalsPage'
import { ResearchPage } from './pages/ResearchPage'
import { InvestmentsPage } from './pages/InvestmentsPage'
import { SettingsPage } from './pages/SettingsPage'
import './App.css'

const navigation = [
  { to: '/research', label: '股票研究', icon: LineChart },
  { to: '/investments', label: '我的投資', icon: BriefcaseBusiness },
]

function formatElapsedTime(startedAt: string, finishedAt?: string | null) {
  const startedMs = new Date(startedAt).getTime()
  const endedMs = finishedAt ? new Date(finishedAt).getTime() : Date.now()
  const elapsedSeconds = Math.max(0, Math.floor((endedMs - startedMs) / 1000))
  const minutes = Math.floor(elapsedSeconds / 60)
  const seconds = elapsedSeconds % 60

  if (minutes <= 0) {
    return `${seconds} 秒`
  }

  return `${minutes} 分 ${String(seconds).padStart(2, '0')} 秒`
}

function getSyncBannerTitle(activeSyncRun: ActiveSyncRun, status?: string) {
  if (status === 'partial') return `${activeSyncRun.label}部分完成`
  if (status === 'skipped') return `${activeSyncRun.label}已略過`
  if (status === 'completed') {
    return `${activeSyncRun.label}已完成`
  }

  if (status === 'failed') {
    return `${activeSyncRun.label}失敗`
  }

  return `${activeSyncRun.label}進行中`
}

function isSyncLookupGracePeriod(activeSyncRun: ActiveSyncRun | null) {
  if (!activeSyncRun) {
    return false
  }

  return Date.now() - new Date(activeSyncRun.started_at).getTime() < 15_000
}

function RequireSession({ children }: { children: ReactElement }) {
  return useSession().user === null ? <Navigate to="/login" replace /> : children
}

function AppShell() {
  const session = useSession()
  const logout = useMutation({ mutationFn: session.logout })
  const activeUserId = getActiveUserId()
  const [activeSyncRun, setActiveSyncRunState] = useState<ActiveSyncRun | null>(() => getActiveSyncRun())

  useEffect(() => {
    return subscribeStorageUpdated(() => {
      setActiveSyncRunState(getActiveSyncRun())
    })
  }, [])

  const syncProgressQuery = useQuery({
    queryKey: ['app-sync-progress', activeSyncRun?.run_id],
    queryFn: () => api.getSyncProgress(activeSyncRun!.run_id),
    enabled: activeSyncRun !== null,
    retry: false,
    staleTime: 0,
    refetchOnWindowFocus: true,
    refetchInterval: (query) => {
      if (!activeSyncRun) {
        return false
      }

      const status = query.state.data?.status
      return status && status !== 'running' ? false : 1000
    },
    refetchIntervalInBackground: true,
  })

  useEffect(() => {
    if (!activeSyncRun || !syncProgressQuery.error) {
      return
    }

    if (
      isApiError(syncProgressQuery.error) &&
      syncProgressQuery.error.status === 404 &&
      !isSyncLookupGracePeriod(activeSyncRun)
    ) {
      clearActiveSyncRun()
    }
  }, [activeSyncRun, syncProgressQuery.error])

  const syncProgress = syncProgressQuery.data
  const syncStatus = syncProgress?.status ?? (syncProgressQuery.isPending ? 'running' : undefined)
  const syncFinishedAt = syncProgress?.finished_at
  const syncErrorMessage = syncProgress?.error_message
  const syncCurrentCode = syncProgress?.current_code
  const showSyncBanner =
    activeSyncRun !== null &&
    (syncProgress !== undefined ||
      syncProgressQuery.isPending ||
      (syncProgressQuery.error && isSyncLookupGracePeriod(activeSyncRun)))
  const syncProgressPercent =
    syncProgress && syncProgress.total_codes > 0
      ? Math.round((syncProgress.completed_codes / syncProgress.total_codes) * 100)
      : undefined
  const syncSummary =
    syncProgress && syncProgress.total_codes > 0
      ? `已完成 ${syncProgress.completed_codes} / ${syncProgress.total_codes}，已處理 ${syncProgress.synced_codes}，跳過 ${syncProgress.skipped_codes.length}，失敗 ${syncProgress.failed_codes.length}，資料待補 ${syncProgress.pending_codes.length}`
      : '正在向後端建立同步狀態，切換頁面不會中斷更新。'
  const syncCaption = syncStatus === 'running' && syncCurrentCode
    ? `目前正在同步 ${syncCurrentCode}。`
    : syncStatus === 'completed'
      ? `總耗時 ${formatElapsedTime(activeSyncRun?.started_at ?? new Date().toISOString(), syncFinishedAt)}。`
      : syncStatus === 'skipped'
        ? '此次同步已略過，原因保存在同步任務歷史。'
      : (syncStatus === 'failed' || syncStatus === 'partial')
        ? syncErrorMessage ?? '同步未完成，請到工作區設定頁確認錯誤訊息。'
        : '同步由後端持續執行中，離開設定頁後仍可稍後回來查看進度。'

  return (
    <div className="app-shell">
      <aside className="app-sidebar">
        <div className="sidebar-content">
          <div className="brand-block">
            <p className="brand-kicker">Taiwan Paper Trading</p>
            <h1>Make Money Easy</h1>
            <p className="brand-copy">
              把工作區、同步資料、回測與策略執行集中在同一個介面裡，讓你可以用更穩定的節奏管理台股交易流程。
            </p>
          </div>

          <nav className="main-nav" aria-label="主要功能">
            {navigation.map(({ to, label, icon: Icon }) => (
              <NavLink key={to} to={to} className="nav-link">
                <Icon size={18} />
                {label}
              </NavLink>
            ))}
          </nav>
          <nav className="secondary-nav" aria-label="設定"><NavLink to="/settings" className="nav-link"><ListChecks size={18} />設定</NavLink></nav>

          {activeUserId !== null ? (
            <button
              className="ghost-button ghost-button--sidebar"
              type="button"
              disabled={logout.isPending}
              onClick={() => logout.mutate()}
            >
              <LogOut size={16} />
              登出
            </button>
          ) : null}
          {logout.error ? <p role="alert">{logout.error.message}</p> : null}
        </div>
      </aside>

      <main className="app-main">
        {showSyncBanner ? (
          <div className={`global-sync-banner ${syncStatus === 'failed' ? 'global-sync-banner--failed' : ''}`}>
            <div className="global-sync-banner__copy">
              <div className="global-sync-banner__head">
                <span className="global-sync-banner__kicker">同步狀態</span>
                <strong>{getSyncBannerTitle(activeSyncRun!, syncStatus)}</strong>
              </div>

              <p>{syncSummary}</p>
              <p className="global-sync-banner__caption">{syncCaption}</p>

              {syncProgress ? (
                <div className="global-sync-banner__meta">
                  <span>耗時 {formatElapsedTime(activeSyncRun!.started_at, syncFinishedAt)}</span>
                  {syncProgressPercent !== undefined ? <span>進度 {syncProgressPercent}%</span> : null}
                </div>
              ) : null}
            </div>

            <div className="global-sync-banner__actions">
              {syncStatus === 'running' || syncStatus === undefined ? (
                <span className="setup-progress-badge">
                  <LoaderCircle className="spinning-icon" size={14} />
                  同步中
                </span>
              ) : null}
              <Link className="ghost-button" to="/settings">
                前往同步頁
              </Link>
              {syncStatus === 'completed' || syncStatus === 'failed' ? (
                <button className="icon-button" type="button" onClick={clearActiveSyncRun} aria-label="清除同步狀態">
                  <X size={16} />
                </button>
              ) : null}
            </div>
          </div>
        ) : null}

        <div className="app-main-content">
          <Routes>
            <Route path="/" element={<Navigate to={activeUserId ? '/research' : '/login'} replace />} />
            <Route path="/research" element={<RequireSession><ResearchPage /></RequireSession>} />
            <Route path="/investments" element={<RequireSession><InvestmentsPage /></RequireSession>} />
            <Route path="/settings" element={<RequireSession><SettingsPage /></RequireSession>} />
            <Route
              path="/dashboard"
              element={
                <RequireSession>
                  <DashboardPage />
                </RequireSession>
              }
            />
            <Route
              path="/market"
              element={
                <RequireSession>
                  <MarketPage />
                </RequireSession>
              }
            />
            <Route
              path="/backtests/:resultId?"
              element={
                <RequireSession>
                  <ResearchPage />
                </RequireSession>
              }
            />
            <Route path="/backtests/compare" element={<RequireSession><ResearchPage /></RequireSession>} />
            <Route
              path="/signals"
              element={
                <RequireSession>
                  <StrategySignalsPage />
                </RequireSession>
              }
            />
            <Route path="/logs" element={<Navigate to="/backtests" replace />} />
            <Route path="/setup" element={<SetupPage />} />
            <Route path="/members" element={session.user?.is_admin ? <MembersPage /> : <p role="alert">此頁面需要管理權限。</p>} />
            <Route path="*" element={<Navigate to={activeUserId ? '/research' : '/login'} replace />} />
          </Routes>
        </div>
      </main>
    </div>
  )
}

function SessionRoutes() {
  const session = useSession()
  if (session.status === 'checking') return <p role="status">正在驗證登入狀態…</p>
  if (session.status === 'error') return <main><p role="alert">無法確認登入狀態，請重試。</p><button onClick={session.retry}>重試</button></main>
  return (
    <Routes>
      <Route path="/login" element={session.user ? <Navigate to="/research" replace /> : <LoginPage />} />
      <Route path="/*" element={session.user ? <AppShell /> : <Navigate to="/login" replace />} />
    </Routes>
  )
}

function App() {
  return <SessionProvider><SessionRoutes /></SessionProvider>
}

export default App
