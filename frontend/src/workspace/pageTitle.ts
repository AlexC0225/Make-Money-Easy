const portfolio: Record<string, string> = {
  history: '股數紀錄', holding: '持股研究', journal: '交易日誌', paper: '持倉與模擬',
}
const research: Record<string, string> = {
  market: '市場探索', revenue: '基本面', disclosures: '事件', candidates: '精選股票',
  chart: '行情與理由', us: '美股研究', watchlist: '關注清單', validation: '策略研究', backtest: '回測驗證',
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
  if (path === '/research') label = Object.hasOwn(research, view) ? research[view] : '精選股票'
  if (!label && /^\/backtests(?:\/\d+)?$/.test(path)) label = '回測驗證'
  return label ? label + '｜Make Money Easy' : 'Make Money Easy'
}
