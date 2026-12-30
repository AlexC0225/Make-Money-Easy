import { useEffect, useState } from 'react'
import type { Quote } from '../../api/contracts'

function marketTime(value: string | null) {
  return value ? `${new Date(value).toLocaleString('zh-TW', { timeZone: 'Asia/Taipei', hour12: false })}（台灣時間）` : '未知'
}

export function QuoteQuality({ quote, receivedAt }: { quote: Quote; receivedAt: number }) {
  const [elapsed, setElapsed] = useState(() => Math.max(0, (Date.now() - receivedAt) / 1000))
  useEffect(() => {
    const cachedSeconds = Math.max(0, (Date.now() - receivedAt) / 1000)
    const started = performance.now()
    const timer = window.setInterval(() => setElapsed(cachedSeconds + (performance.now() - started) / 1000), 1000)
    return () => window.clearInterval(timer)
  }, [receivedAt])
  const age = quote.price_age_seconds === null ? null : quote.price_age_seconds + elapsed
  const stale = quote.freshness_status === 'stale' || (quote.freshness_status === 'fresh' && age !== null && age > quote.freshness_policy.max_age_seconds)
  const reason = stale ? '價格已過期，不能用於成交。' : quote.freshness_reason
  return <div className="info-card">
    <strong>{reason}</strong>
    <p>價格來源時間：{marketTime(quote.price_as_of)}</p>
    <p>系統取得時間：{marketTime(quote.observed_at)}</p>
    <p>價格年齡：{age === null ? '未知' : `${Math.floor(age)} 秒`}</p>
    <p>成交時效上限：{quote.freshness_policy.max_age_seconds} 秒</p>
    <p>來源時間代表報價快照；不保證此價格現在仍可成交。</p>
  </div>
}
