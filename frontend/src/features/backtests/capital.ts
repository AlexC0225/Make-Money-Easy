import { useState } from 'react'
import { isApiError } from '../../api/client'
import { useSession } from '../../shared/session/session'
import { useDeskScope } from '../../workspace/scope'
import { useAccountAssets } from '../holdings/holdingResearch'
import type { Currency } from '../portfolio/assetTypes'
import type { AssetScope } from '../portfolio/assetScope'

type CashInput = { cash_scope?: AssetScope; expected_cash?: number; initial_cash?: number; capital?: number }

export function useCapital(currency: Currency) {
  const { localPersonalMode } = useSession()
  const { scope, owners } = useDeskScope()
  const assets = useAccountAssets(localPersonalMode)
  const [custom, setCustom] = useState(!localPersonalMode)
  const [input, setInput] = useState(localPersonalMode ? '' : currency === 'TWD' ? '1000000' : '10000')
  const snapshot = assets.data?.snapshot
  const synced = snapshot ? owners.reduce((sum, key) => sum + snapshot.summaries[key].cash[currency], 0) : 0
  const amount = custom ? Number(input) : synced
  const pending = !custom && assets.isPending
  const problem = pending ? '正在核對現金…'
    : !custom && (assets.isError || !snapshot) ? '尚無可核對的現金快照，可手動輸入本金。'
    : !Number.isFinite(amount) || amount <= 0 ? (custom ? '請輸入大於零的本金。' : '這個帳戶沒有可用的同幣別現金。')
    : amount > (currency === 'TWD' ? 1e12 : 1e9) ? '本金超出模擬上限。' : ''
  const payload: CashInput = !custom ? { cash_scope: scope, expected_cash: synced }
    : currency === 'TWD' ? { initial_cash: amount } : { capital: amount }
  return {
    amount, payload, ready: !problem, problem, custom, scope, currency, input, setInput,
    async refreshOnConflict(error: unknown) {
      if (!custom && isApiError(error) && error.status === 409) await assets.refetch()
    },
    local: localPersonalMode, stale: !custom && assets.data?.stale, timestamp: snapshot?.imported_at,
    toggle() {
      if (!custom && !input && synced > 0) setInput(String(Number(synced.toFixed(2))))
      setCustom(!custom)
    },
  }
}
