import type { MinuteSampleQuality as Quality } from '../../api/contracts'
import { jobTime } from '../../shared/jobStatus'

const labels: Record<string, string> = {
  invalid_response_shape: '來源回應欄位不符', wrong_symbol: '股票代碼不符', wrong_granularity: '並非要求的 1 分鐘資料',
  unsupported_market: '尚未支援此商品／市場的分鐘契約', empty_sample: '沒有樣本', too_many_records: '超出單日樣本上限',
  invalid_bar_shape: 'K 棒欄位不完整', unknown_timezone: '時間缺少時區', outside_requested_date: '資料超出要求日期',
  outside_session: '資料超出一般交易時段', non_minute_timestamp: '時間不在整分鐘邊界', duplicate_timestamp: '時間重複',
  out_of_order: '來源時間未依要求遞增', invalid_timestamp: '時間無法解析', invalid_ohlc: 'OHLC 價格不合理',
  invalid_volume: '成交量不合理', no_traded_volume: '整份樣本沒有成交量',
}
const timeLabels: Record<string, string> = { start: '分鐘起點（部署宣告）', end: '分鐘終點（部署宣告）', unknown: '未知' }
const adjustmentLabels: Record<string, string> = { adjusted: '還原（部署宣告）', unadjusted: '未還原（部署宣告）', unknown: '未知' }

export function MinuteSampleQuality({ quality }: { quality: Quality }) {
  return <div>
    <p>來源粒度：{quality.granularity === '1m' ? '1 分鐘' : '未確認為分鐘資料'}。</p>
    <p>原始樣本筆數：{quality.bar_count}；零成交量：{quality.zero_volume_bars} 筆。</p>
    <p>價格時間：{quality.first_price_time ? jobTime(quality.first_price_time) : '未知'} ～ {quality.last_price_time ? jobTime(quality.last_price_time) : '未知'}</p>
    <p>時間標籤：{timeLabels[quality.timestamp_label] ?? '未知'}；價格調整：{adjustmentLabels[quality.adjustment] ?? '未知'}。</p>
    <p>量單位：{quality.volume_unit === 'board_lot' ? '張，未轉換原始值' : '未知'}；零量不代表可成交。</p>
    <p>開收盤邊界標籤：{quality.session_boundaries_covered ? '已涵蓋' : '尚未確認完整涵蓋'}。</p>
    {quality.issues.length ? <ul>{quality.issues.map((issue) => <li key={issue}>{labels[issue] ?? '未識別的品質問題'}</li>)}</ul> : <p>未發現欄位或時間格式錯誤；仍需檢查覆蓋與來源契約。</p>}
    {quality.gaps.length ? <ul>{quality.gaps.map((gap) => <li key={`${gap.after}-${gap.before}`}>
      {jobTime(gap.after)} ～ {jobTime(gap.before)}：缺少 {gap.missing_labels} 個分鐘標籤；原因未知，不補值。
    </li>)}</ul> : <p>已提供的標籤之間沒有發現缺口；不代表所有歷史皆完整。</p>}
    <details><summary>樣本內容識別</summary>{quality.content_hash}</details>
  </div>
}
