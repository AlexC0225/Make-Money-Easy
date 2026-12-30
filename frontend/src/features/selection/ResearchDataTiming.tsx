import type { ResearchDataTiming as Timing } from '../../api/contracts'
import { delayLabels } from './researchTiming'

export function ResearchDataTiming({ timing }: { timing?: Timing }) {
  if (!timing) return <p>此舊批次未保存資料粒度與價格時間標示，請參考原資料品質紀錄。</p>
  return <div>
    <p>資料粒度：日線（1 日）</p>
    <p>價格所屬交易日：{timing.price_as_of ?? '未知'}；來源僅提供日期，未推定盤中時間。</p>
    <p>資料時效：{delayLabels[timing.delay_status] ?? '未知'}</p>
  </div>
}
