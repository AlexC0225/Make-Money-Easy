import type { CandidateBatchSummary } from '../../api/contracts'

export const delayLabels: Record<string, string> = {
  end_of_day: '收盤資料，非即時報價', stale: '資料過期', pending: '等待收盤來源確認',
  missing: '尚無資料', insufficient_history: '歷史長度不足', incomplete: '資料不完整',
  calendar_unavailable: '交易日曆無法確認', not_tradable: '最新日線不可交易', unknown: '未知',
}

export function batchTimingLabel(batch: CandidateBatchSummary) {
  const timing = Object.values(batch.data_timing ?? {})
  const dates = [...new Set(timing.map((item) => item.price_as_of).filter((day): day is string => Boolean(day)))].sort()
  const delays = [...new Set(timing.map((item) => delayLabels[item.delay_status] ?? '未知'))]
  const dateRange = dates.length ? (dates[0] === dates.at(-1) ? dates[0] : `${dates[0]}～${dates.at(-1)}`) : '未知'
  const context = batch.analysis_context === 'after_close' ? '收盤分析' : '盤中訊號'
  return `${context} · ${timing.length ? '日線' : '粒度未記錄'} · 價格日 ${dateRange} · ${delays.join('、') || '時效未記錄'}`
}
