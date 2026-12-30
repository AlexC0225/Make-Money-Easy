import type { BacktestResult } from '../../api/contracts'

export function ExecutionPolicyDetails({ result }: { result: BacktestResult }) {
  const policy = result.result.execution_policy
  return (
    <>
      <p>引擎版本：{result.engine_version ?? '未知'}；資料版本：{result.data_version ?? '未知'}</p>
      {result.version_status !== 'recorded' ? <p className="muted-text">此結果未保存完整版本證據；保留原始數值，不以目前設定補造歷史。</p> : null}
      {!policy ? <p className="muted-text">{result.execution_policy_notice ?? '舊版回測未保存完整成交政策，無法直接與新政策結果對照。'}</p> : (
        <div className="info-card">
          <strong>{policy.label}</strong>
          <p>政策版本：{policy.id} / {policy.version}</p>
          {policy.rules?.map((rule) => <p key={rule}>{rule}</p>)}
          {policy.fee_rate == null ? <p>手續費率未記錄，不以目前費率補算。</p> : <p>手續費率 {(policy.fee_rate * 100).toFixed(4)}%。</p>}
          <p>最低手續費：{policy.minimum_fee == null ? '未知' : `${policy.minimum_fee} 元`}；賣出稅率：{policy.tax_rate == null ? '未知' : `${(policy.tax_rate * 100).toFixed(4)}%`}；滑價：{policy.slippage_bps == null ? '未知' : `${policy.slippage_bps} bps`}。</p>
          <p>{policy.comparison_note}</p>
          {policy.limitations?.map((limitation) => <p key={limitation}>{limitation}</p>)}
        </div>
      )}
    </>
  )
}
