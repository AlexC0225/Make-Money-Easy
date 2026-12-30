import type { PaperAllocationPolicy, PaperExecutionPolicy } from '../../api/contracts'

export function PaperPolicyDetails({ execution, allocation }: {
  execution?: PaperExecutionPolicy | null
  allocation?: PaperAllocationPolicy | null
}) {
  return <div className="muted-text">
    {execution ? <>
      <p>成交政策：{execution.id} / {execution.version}</p>
      <p>{execution.label}</p>
      <p>手續費率：{execution.fee_rate == null ? '未知' : `${(execution.fee_rate * 100).toFixed(4)}%`}；最低手續費：{execution.minimum_fee ?? '未知'} 元；賣出稅率：{execution.tax_rate == null ? '未知' : `${(execution.tax_rate * 100).toFixed(4)}%`}；滑價：{execution.slippage_bps ?? '未知'} bps。</p>
      <p>{execution.comparison_note}</p>
    </> : <p>成交政策未保存，不以目前設定補造歷史。</p>}
    {allocation ? <>
      <p>配置政策：{allocation.id} / {allocation.version}</p>
      <p>排序版本：{allocation.entry_ranking.version}</p>
      <p>{allocation.notice}</p>
      <p>{allocation.entry_ranking.notice}</p>
    </> : <p>排序政策未保存。</p>}
  </div>
}
