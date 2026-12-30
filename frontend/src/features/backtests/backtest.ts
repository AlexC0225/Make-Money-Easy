import type { BacktestResult } from '../../api/contracts'

export function executionTimingLabel(result: BacktestResult | null) {
  if (result?.result.execution_timing === 'next_market_open') return '隔日開盤執行'
  if (result?.execution_policy_status === 'legacy_same_close') return '舊版同收盤（理想化）'
  return '成交時點未記錄'
}

