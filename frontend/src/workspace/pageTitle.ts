const portfolio: Record<string, string> = {
  history: '股數紀錄', holding: '持股研究', journal: '交易日誌', paper: '持倉與模擬',
}
const research: Record<string, string> = {
  intraday: '盤中看盤', market: '市場盤後', coverage: '資料範圍', industry: '產業強弱', 'us-backtest': '美股回測', revenue: '基本面', disclosures: '事件', candidates: '今日機會',
  compare: '回測比較', chart: '個股判讀', us: '美股研究', watchlist: '關注與決策', validation: '策略驗證', backtest: '回測驗證',
}
const pages: Record<string, string> = {
  '/settings': '設定', '/login': '登入', '/setup': '初始設定', '/members': '成員管理',
  '/dashboard': '個股行情', '/market': '市場總覽', '/signals': '策略訊號', '/backtests/compare': '回測比較',
}

// Only allow known page names in tab history, keeping account names and symbols private.
export function workspaceTitle(pathname: string, search: string) {
  const path = pathname.replace(/\/$/, '')
  const view = new URLSearchParams(search).get('view') ?? ''
  let label = pages[path]
  if (path === '/investments') label = Object.hasOwn(portfolio, view) ? portfolio[view] : '資產總覽'
  if (path === '/research') label = Object.hasOwn(research, view) ? research[view] : '市場盤後'
  if (path === '/research' && view === 'candidates') {
    const params = new URLSearchParams(search)
    if (params.get('candidate_industry')) label = '產業強弱'
    else if (params.get('list') === 'ranked') label = '全部台股策略命中'
  }
  if (!label && /^\/backtests(?:\/\d+)?$/.test(path)) label = '回測驗證'
  return label ? label + '｜Make Money Easy' : 'Make Money Easy'
}
