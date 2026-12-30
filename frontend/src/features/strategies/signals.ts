import type { StrategySignal } from '../../api/contracts'

export type SignalTab = 'SELL' | 'HOLD' | 'BUY' | 'BLOCKED' | 'UNKNOWN'

export function signalCategory(signal: Pick<StrategySignal, 'signal' | 'actionable'>): SignalTab {
  const normalized = signal.signal.trim().toUpperCase()
  if (normalized === 'BLOCKED') return 'BLOCKED'
  if (normalized !== 'BUY' && normalized !== 'SELL' && normalized !== 'HOLD') return 'UNKNOWN'
  return signal.actionable ? normalized : 'BLOCKED'
}

export const signalTabLabels: Record<SignalTab, string> = {
  BUY: 'BUY', SELL: 'SELL', HOLD: 'HOLD', BLOCKED: '不可執行', UNKNOWN: '未知',
}
