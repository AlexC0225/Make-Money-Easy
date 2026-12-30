import type { DailyDataReadiness } from '../../api/contracts'

const labels: Record<DailyDataReadiness['status'], string> = {
  ready: '資料就緒', pending: '等待收盤資料', stale: '資料過期', missing: '尚無資料',
  incomplete: '資料不完整', insufficient_history: '歷史長度不足', calendar_unavailable: '交易日曆無法確認',
  signal_stale: '訊號已過期', unknown: '資料品質未知', not_tradable: '最新日線不可交易',
}

export function DailyDataStatus({ state }: { state?: DailyDataReadiness | null }) {
  if (!state) return <p className="muted-text">此紀錄未保存資料品質，請重新檢查。</p>
  return <div className="info-card">
    <strong>{labels[state.status]}</strong>
    <p>最後資料日：{state.latest_data_date ?? '無資料'}</p>
    <p>預期資料日：{state.expected_data_date ?? '無法確認'}</p>
    <p>來源確認時間：{state.source_fetched_at ? `${new Date(state.source_fetched_at).toLocaleString('zh-TW', { hour12: false, timeZone: 'Asia/Taipei' })}（台灣時間）` : '未記錄'}</p>
    <p>{state.reason}</p>
    {state.missing_dates.length > 0 ? <p>缺少日期：{state.missing_dates.slice(0, 8).join('、')}{state.missing_dates.length > 8 ? '…' : ''}</p> : null}
    {state.retryable ? <p>可重新同步後再檢查；同步完成不等於資料已就緒。</p> : null}
  </div>
}
