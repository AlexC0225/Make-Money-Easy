import type { BacktestResult } from '../types/api'

export function ExecutionPolicyDetails({ result }: { result: BacktestResult }) {
  const policy = result.result.execution_policy
  if (!policy) {
    return <p className="muted-text">{result.execution_policy_notice ?? '舊版回測未保存完整成交政策，無法直接與新政策結果對照。'}</p>
  }
  return (
    <div className="info-card">
      <strong>{policy.label}</strong>
      <p>政策版本：{policy.id} / {policy.version}</p>
      {policy.rules?.map((rule) => <p key={rule}>{rule}</p>)}
      <p>手續費 {(policy.fee_rate * 100).toFixed(4)}%（最低 {policy.minimum_fee} 元）；賣出稅率 {(policy.tax_rate * 100).toFixed(4)}%；滑價 {policy.slippage_bps} bps。</p>
      <p>{policy.comparison_note}</p>
      {policy.limitations?.map((limitation) => <p key={limitation}>{limitation}</p>)}
    </div>
  )
}
