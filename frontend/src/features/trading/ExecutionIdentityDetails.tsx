import type { ExecutionIdentity } from '../../api/contracts'

export function ExecutionIdentityDetails({ identity }: { identity?: ExecutionIdentity | null }) {
  if (!identity) return null
  return <div className="muted-text">
    <p>{identity.disposition === 'replayed'
      ? `讀取原執行 #${identity.original_signal_id}（本次未新增成交）`
      : identity.disposition === 'retry'
        ? `重試執行 #${identity.original_signal_id}，來源 #${identity.retry_of_id}`
        : `新執行 #${identity.original_signal_id}`}</p>
    <p>第 {identity.attempt} 次嘗試</p>
    {identity.replay_count > 0 ? <p>已處理重送：{identity.replay_count} 次</p> : null}
    <details><summary>重送與重試規則</summary>
      <p>同成員、股票、策略版本、分析情境、行情截止日期、台灣執行日期與下單設定共用執行識別。已成交或已跳過者讀回原結果；拒單、資料阻擋或失敗者可重新嘗試，保留前次紀錄。</p>
      <p>執行識別：{identity.key}</p>
    </details>
  </div>
}
